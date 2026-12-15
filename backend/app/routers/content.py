"""Research, ideas, scripts, rendering, assets and media files."""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import tenancy, worker
from ..db import get_db
from ..models import IDEA_STATUSES, Asset, Idea, Job, ResearchCycle, Script, TrendSignal, Video
from ..security import audit
from ..services import costs, credits, ideas as ideas_svc, llm, media, plans, render, scripts as scripts_svc
from ..services import storyboard as storyboard_svc
from ..services.app_settings import get_setting
from .common import media_url, to_dict

router = APIRouter(prefix="/api")


# ---------------------------------------------------------------- research
@router.get("/research/estimate")
def research_estimate(db: Session = Depends(get_db)):
    n = int(get_setting(db, "research")["ideas_per_cycle"])
    if not llm.available(db):
        return {"usd": 0.0, "mode": "offline idea bank", "note": f"{llm.offline_reason(db)}: curated offline ideas, no cost."}
    batches = max(1, -(-n // 15))
    est = sum(llm.estimate(db, "premium", 9000, 16000) for _ in range(batches))
    return {"usd": round(est, 3), "mode": llm.model_for(db, "premium"), "batches": batches,
            "note": "Upper bound (assumes the full output budget is used). Trend sources are free."}


class ConfirmIn(BaseModel):
    confirmed: bool = False
    n: int | None = Field(default=None, ge=5, le=60)


@router.post("/research/run")
def research_run(body: ConfirmIn, db: Session = Depends(get_db)):
    if llm.available(db) and not body.confirmed:
        est = research_estimate(db)
        b = get_setting(db, "budget")
        if est["usd"] > b["require_confirmation_above_usd"]:
            raise HTTPException(409, {"needs_confirmation": True, "estimate_usd": est["usd"], "description": "research cycle"})
    j = worker.enqueue(db, "research_cycle", {"confirmed": True if body.confirmed or not llm.available(db) else False, "n": body.n}, max_attempts=1)
    worker.kick()
    return {"job_id": j.id}


@router.get("/research/cycles")
def cycles(db: Session = Depends(get_db)):
    return [to_dict(c) for c in db.query(ResearchCycle).order_by(ResearchCycle.id.desc()).limit(20).all()]


@router.get("/research/signals")
def signals(db: Session = Depends(get_db), source: str | None = None, cycle_id: int | None = None):
    q = db.query(TrendSignal)
    if cycle_id:
        q = q.filter_by(cycle_id=cycle_id)
    else:
        last = db.query(ResearchCycle).order_by(ResearchCycle.id.desc()).first()
        if last:
            q = q.filter_by(cycle_id=last.id)
    if source:
        q = q.filter_by(source=source)
    return [to_dict(s) for s in q.order_by(TrendSignal.metric_value.desc().nullslast()).limit(200).all()]


# ---------------------------------------------------------------- ideas
@router.get("/ideas")
def list_ideas(db: Session = Depends(get_db), status: str | None = None, q: str | None = None, sort: str = "score"):
    query = db.query(Idea)
    if status:
        query = query.filter(Idea.status.in_(status.split(",")))
    if q:
        query = query.filter(Idea.title.ilike(f"%{q}%"))
    query = query.order_by(Idea.opportunity_score.desc() if sort == "score" else Idea.created_at.desc())
    counts = {s: db.query(Idea).filter_by(status=s).count() for s in IDEA_STATUSES}
    return {"items": [to_dict(i) for i in query.limit(300).all()], "counts": counts, "weights": ideas_svc.WEIGHTS}


@router.get("/ideas/{idea_id}")
def get_idea(idea_id: int, db: Session = Depends(get_db)):
    i = db.get(Idea, idea_id) or _404()
    return {**to_dict(i), "scripts": [to_dict(s) for s in sorted(i.scripts, key=lambda s: -s.version)]}


class IdeaIn(BaseModel):
    title: str = Field(min_length=3, max_length=300)
    concept: str = ""
    hook: str = ""
    territory: str = ""
    payoff: str = ""
    visual_style: str = ""
    est_duration_s: int = Field(default=45, ge=15, le=90)
    comment_opportunity: str = ""


@router.post("/ideas")
def create_idea(body: IdeaIn, db: Session = Depends(get_db)):
    sc = {d: 5.0 for d in ideas_svc.SCORE_DIMENSIONS}
    i = Idea(**body.model_dump(), scores=sc, opportunity_score=ideas_svc.opportunity_score(sc),
             score_notes={"all": "manual idea — unscored (neutral 5s)"}, generated_by="manual",
             fingerprint=ideas_svc.fingerprint(body.title))
    db.add(i)
    audit(db, "idea.create", "idea", None, {"title": body.title})
    db.commit()
    return to_dict(i)


class IdeaPatch(BaseModel):
    status: str | None = None
    rejection_reason: str | None = None
    scores: dict | None = None
    title: str | None = None
    hook: str | None = None
    concept: str | None = None


@router.patch("/ideas/{idea_id}")
def patch_idea(idea_id: int, body: IdeaPatch, db: Session = Depends(get_db)):
    i = db.get(Idea, idea_id) or _404()
    data = body.model_dump(exclude_none=True)
    if "status" in data and data["status"] not in IDEA_STATUSES:
        raise HTTPException(400, f"status must be one of {IDEA_STATUSES}")
    for k, v in data.items():
        setattr(i, k, v)
    if "scores" in data:
        i.opportunity_score = ideas_svc.opportunity_score(i.scores)
        i.score_notes = {**(i.score_notes or {}), "edited": "scores adjusted by you"}
    audit(db, "idea.update", "idea", i.id, {"fields": list(data)})
    db.commit()
    return to_dict(i)


@router.post("/ideas/{idea_id}/approaches")
def approaches(idea_id: int, body: ConfirmIn, db: Session = Depends(get_db)):
    i = db.get(Idea, idea_id) or _404()
    return {"approaches": ideas_svc.generate_approaches(db, i, confirmed=body.confirmed)}


# ---------------------------------------------------------------- scripts
class ScriptGenIn(BaseModel):
    approach_index: int | None = None
    duration: int | None = Field(default=None, ge=15, le=90)
    confirmed: bool = False


@router.post("/ideas/{idea_id}/scripts")
def gen_script(idea_id: int, body: ScriptGenIn, db: Session = Depends(get_db)):
    i = db.get(Idea, idea_id) or _404()
    approach = (i.approaches or [])[body.approach_index] if body.approach_index is not None and i.approaches and body.approach_index < len(i.approaches) else None
    s = scripts_svc.generate_script(db, i, approach=approach, duration=body.duration, confirmed=body.confirmed)
    return to_dict(s)


@router.get("/scripts")
def list_scripts(db: Session = Depends(get_db), idea_id: int | None = None):
    q = db.query(Script)
    if idea_id:
        q = q.filter_by(idea_id=idea_id)
    return [to_dict(s) for s in q.order_by(Script.created_at.desc()).limit(200).all()]


@router.get("/scripts/{script_id}")
def get_script(script_id: int, db: Session = Depends(get_db)):
    s = db.get(Script, script_id) or _404()
    vids = db.query(Video).filter_by(script_id=s.id).order_by(Video.id.desc()).all()
    return {**to_dict(s), "idea": to_dict(s.idea), "videos": [_video(v) for v in vids]}


@router.patch("/scripts/{script_id}")
def patch_script(script_id: int, body: dict, db: Session = Depends(get_db)):
    s = db.get(Script, script_id) or _404()
    return to_dict(scripts_svc.update_script(db, s, body))


# ---------------------------------------------------------------- render / videos
@router.get("/scripts/{script_id}/render-estimate")
def render_estimate(script_id: int, animate: str = "none", video_mode: str | None = None, db: Session = Depends(get_db)):
    s = db.get(Script, script_id) or _404()
    if video_mode and video_mode not in storyboard_svc.VIDEO_MODES:
        raise HTTPException(400, "video_mode must be free, hero or full")
    return render.estimate(db, s, animate, video_mode)


# ---------------------------------------------------------------- storyboard
def _sb_out(db: Session, s: Script, sb: dict) -> dict:
    shots = []
    for sh in sb.get("shots", []):
        a = db.get(Asset, sh["keyframe_asset_id"]) if sh.get("keyframe_asset_id") else None
        shots.append({**sh, "keyframe_url": media_url(a.path) if a else None,
                      "keyframe_placeholder": bool(a and a.is_placeholder),
                      "scene_purpose": s.scenes[sh["scene_index"]]["purpose"]})
    return {**sb, "shots": shots, "modes": storyboard_svc.VIDEO_MODES, "script_id": s.id}


@router.get("/scripts/{script_id}/storyboard")
def get_storyboard(script_id: int, db: Session = Depends(get_db)):
    s = db.get(Script, script_id) or _404()
    return _sb_out(db, s, storyboard_svc.ensure(db, s))


@router.post("/scripts/{script_id}/storyboard")
def gen_storyboard(script_id: int, body: ConfirmIn, db: Session = Depends(get_db)):
    s = db.get(Script, script_id) or _404()
    return _sb_out(db, s, storyboard_svc.generate(db, s, confirmed=body.confirmed))


class ShotPatch(BaseModel):
    shot_type: str | None = None
    method: str | None = None
    camera: str | None = None
    transition_in: str | None = None
    visual_prompt: str | None = Field(default=None, max_length=1500)
    motion_prompt: str | None = Field(default=None, max_length=1000)
    graphic: dict | None = None
    hero: bool | None = None


@router.patch("/scripts/{script_id}/storyboard/shots/{shot_id}")
def patch_shot(script_id: int, shot_id: str, body: ShotPatch, db: Session = Depends(get_db)):
    s = db.get(Script, script_id) or _404()
    storyboard_svc.ensure(db, s)
    try:
        sb = storyboard_svc.update_shot(db, s, shot_id, body.model_dump(exclude_none=True))
    except KeyError:
        raise HTTPException(404, "Unknown shot")
    return _sb_out(db, s, sb)


@router.post("/scripts/{script_id}/storyboard/approve")
def approve_storyboard(script_id: int, db: Session = Depends(get_db)):
    s = db.get(Script, script_id) or _404()
    sb = dict(storyboard_svc.ensure(db, s))
    sb["approved"] = True
    s.storyboard = sb
    audit(db, "storyboard.approve", "script", s.id)
    db.commit()
    return _sb_out(db, s, sb)


@router.post("/scripts/{script_id}/storyboard/keyframes")
def storyboard_keyframes(script_id: int, body: ConfirmIn, db: Session = Depends(get_db)):
    """Generate (or reuse cached) keyframe images for every live-action shot, for visual review."""
    s = db.get(Script, script_id) or _404()
    sb = dict(storyboard_svc.ensure(db, s))
    shots = [dict(x) for x in sb["shots"]]
    todo = [x for x in shots if x["method"] != "motion_graphic"]
    provider = media.resolve_provider(db, "image")
    if provider != "local" and not body.confirmed:
        from ..providers import images as ip
        est = costs.estimate_media(ip.PROVIDERS[provider][2], len(todo))
        if est > get_setting(db, "budget")["require_confirmation_above_usd"]:
            raise HTTPException(409, {"needs_confirmation": True, "estimate_usd": round(est, 4),
                                      "description": f"{len(todo)} keyframe images via {provider} (cached ones are free)"})
    for x in todo:
        a = media.scene_image(db, prompt=x["visual_prompt"] or s.title, style=s.visual_style, script_id=s.id,
                              scene_index=x["scene_index"], confirmed=True)
        x["keyframe_asset_id"] = a.id
    sb["shots"] = shots
    s.storyboard = sb
    db.commit()
    return _sb_out(db, s, sb)


class RenderIn(BaseModel):
    edit_styles: list[str] = ["cinematic"]
    hook_variants: int = Field(default=1, ge=1, le=3)
    animate: str = Field(default="none", pattern="^(none|hook|all)$")
    video_mode: str | None = Field(default=None, pattern="^(free|hero|full)$")
    voice_style: str = "calm_narrator_m"
    music_asset_id: int | None = None
    fps: int = Field(default=30, ge=24, le=60)
    confirmed: bool = False


@router.post("/scripts/{script_id}/render")
def render_script(script_id: int, body: RenderIn, db: Session = Depends(get_db)):
    s = db.get(Script, script_id) or _404()
    mode = body.video_mode or {"none": "free", "hook": "hero", "all": "full"}[body.animate]
    est = render.estimate(db, s, body.animate, mode)
    n_videos = len(body.edit_styles) * body.hook_variants
    total = est["total_usd"]  # assets are cached and shared across variants
    if total > 0:
        try:
            costs.guard(db, total, f"render ({n_videos} video(s))", confirmed=body.confirmed)
        except costs.ConfirmationRequired as e:
            raise HTTPException(409, {"needs_confirmation": True, "estimate_usd": e.estimate, "description": e.description})
    for style in body.edit_styles:
        if style not in render.EDIT_STYLES:
            raise HTTPException(400, f"Unknown edit style {style}")
    # Rendering itself (FFmpeg on our servers) costs credits per started output minute, refunded on failure.
    out_s = sum(float(r.get("seconds") or 0) for r in est.get("shots", [])) or 30.0
    per_video = credits.render_cost(db, out_s)
    if tenancy.current(db) is not None:
        from ..services import permissions

        ws = tenancy.current(db)
        permissions.require_quota(db, ws, "renders_per_month", n_videos)
        permissions.require_quota(db, ws, "storage_mb", 1)
        worker.check_capacity(db, n_videos)
        need = per_video * n_videos + plans.credits_for_usd(db, total)
        bal = credits.balance(db)
        if need > bal + 1e-9:
            raise credits.InsufficientCredits(need, bal, f"Rendering {n_videos} video(s)")
    created = []
    for style in body.edit_styles:
        for k in range(body.hook_variants):
            v = Video(script_id=s.id, idea_id=s.idea_id, edit_style=style, variant="ABC"[k], fps=body.fps, video_mode=mode)
            db.add(v)
            db.flush()
            charged = 0.0
            if tenancy.current(db) is not None:
                credits.charge(db, per_video, "video_render", f"Render video #{v.id} ({style}, {out_s / 60:.1f} min)",
                               "video", v.id)
                charged = per_video
            worker.enqueue(db, "render_video", {"video_id": v.id, "animate": body.animate, "video_mode": mode,
                                                "voice_style": body.voice_style, "credits": charged,
                                                "music_asset_id": body.music_asset_id, "confirmed": True}, max_attempts=2)
            created.append(v.id)
    s.idea.status = "in_production"
    db.commit()
    worker.kick()
    return {"video_ids": created, "estimate": est,
            "credits": {"render_per_video": per_video, "ai_estimate": plans.credits_for_usd(db, total)}}


def _video(v: Video) -> dict:
    d = to_dict(v)
    d["url"] = media_url(v.path)
    d["thumbnail_url"] = media_url(v.thumbnail_path)
    return d


@router.get("/videos")
def list_videos(db: Session = Depends(get_db), status: str | None = None):
    q = db.query(Video)
    if status:
        q = q.filter(Video.status.in_(status.split(",")))
    out = []
    for v in q.order_by(Video.id.desc()).limit(200).all():
        d = _video(v)
        d.update(_video_copy(db, v))
        job = db.query(Job).filter(Job.kind == "render_video").order_by(Job.id.desc()).all()
        j = next((x for x in job if (x.payload or {}).get("video_id") == v.id), None)
        d["job"] = {"status": j.status, "progress": j.progress, "error": j.last_error} if j else None
        out.append(d)
    return out


@router.get("/videos/{video_id}")
def get_video(video_id: int, db: Session = Depends(get_db)):
    v = db.get(Video, video_id) or _404()
    s = db.get(Script, v.script_id) if v.script_id else None
    return {**_video(v), **_video_copy(db, v), "script": to_dict(s) if s else None}


def _video_copy(db: Session, v: Video) -> dict:
    """Title / caption / hashtags for a video, from its script or (Clipping Studio) its clip."""
    if v.source == "clip" and v.clip_id:
        from ..models import Clip

        c = db.get(Clip, v.clip_id)
        return {"title": (c.title if c else "") or "Clip", "caption": (c.description or c.title or "") if c else "",
                "hashtags": (c.hashtags or []) if c else [], "clip_project_id": c.project_id if c else None}
    s = db.get(Script, v.script_id) if v.script_id else None
    return {"title": s.title if s else "", "caption": s.tiktok_caption if s else "", "hashtags": s.hashtags if s else []}


class ReviewIn(BaseModel):
    action: str = Field(pattern="^(approve|reject)$")
    notes: str | None = None


@router.post("/videos/{video_id}/review")
def review(video_id: int, body: ReviewIn, db: Session = Depends(get_db)):
    v = db.get(Video, video_id) or _404()
    if v.status not in ("rendered", "approved", "rejected"):
        raise HTTPException(400, f"Video is {v.status}")
    from ..models import utcnow
    v.status = "approved" if body.action == "approve" else "rejected"
    v.review_notes = body.notes
    v.approved_at = utcnow() if body.action == "approve" else None
    audit(db, f"video.{body.action}", "video", v.id, {"notes": body.notes})
    db.commit()
    return _video(v)


@router.delete("/videos/{video_id}")
def delete_video(video_id: int, db: Session = Depends(get_db)):
    v = db.get(Video, video_id) or _404()
    from ..models import Publication
    if db.query(Publication).filter(Publication.video_id == v.id, Publication.status.notin_(["cancelled", "failed"])).first():
        raise HTTPException(400, "Video has an active publication; cancel it first")
    for p in (v.path, v.thumbnail_path):
        if p:
            media.abs_path(p).unlink(missing_ok=True)
    db.query(Publication).filter(Publication.video_id == v.id).delete()
    db.delete(v)
    audit(db, "video.delete", "video", video_id)
    db.commit()
    return {"deleted": True}


# ---------------------------------------------------------------- assets
@router.get("/assets")
def assets(db: Session = Depends(get_db), kind: str | None = None, script_id: int | None = None):
    q = db.query(Asset)
    if kind:
        q = q.filter_by(kind=kind)
    if script_id:
        q = q.filter_by(script_id=script_id)
    return [{**to_dict(a), "url": media_url(a.path)} for a in q.order_by(Asset.id.desc()).limit(300).all()]


class ImageGenIn(BaseModel):
    prompt: str = Field(min_length=3, max_length=4000)
    style: str = "dark atmospheric mysteries"
    provider: str | None = None
    confirmed: bool = False


@router.post("/assets/generate-image")
def generate_image(body: ImageGenIn, db: Session = Depends(get_db)):
    try:
        a = media.scene_image(db, prompt=body.prompt, style=body.style, script_id=None, scene_index=None,
                              confirmed=body.confirmed, force_provider=body.provider)
    except costs.ConfirmationRequired as e:
        raise HTTPException(409, {"needs_confirmation": True, "estimate_usd": e.estimate, "description": e.description})
    return {**to_dict(a), "url": media_url(a.path)}


class SceneImageIn(BaseModel):
    confirmed: bool = False


@router.post("/scripts/{script_id}/scenes/{idx}/image")
def scene_preview(script_id: int, idx: int, body: SceneImageIn, db: Session = Depends(get_db)):
    s = db.get(Script, script_id) or _404()
    if idx >= len(s.scenes):
        raise HTTPException(404, "No such scene")
    sc = s.scenes[idx]
    try:
        a = media.scene_image(db, prompt=sc["visual_prompt"] or s.title, style=sc.get("style") or s.visual_style,
                              script_id=s.id, scene_index=idx, confirmed=body.confirmed)
    except costs.ConfirmationRequired as e:
        raise HTTPException(409, {"needs_confirmation": True, "estimate_usd": e.estimate, "description": e.description})
    return {**to_dict(a), "url": media_url(a.path)}


ALLOWED_AUDIO = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"}


@router.post("/assets/upload")
async def upload_asset(kind: str = Form(...), license: str = Form(...), license_notes: str = Form(""),
                       file: UploadFile = File(...), db: Session = Depends(get_db)):
    if kind not in ("music", "sfx", "image"):
        raise HTTPException(400, "kind must be music, sfx or image")
    if len(license.strip()) < 3:
        raise HTTPException(400, "Record the licence (e.g. 'Epidemic Sound subscription', 'CC0', 'my own recording')")
    ext = Path(file.filename or "").suffix.lower()
    if kind in ("music", "sfx") and ext not in ALLOWED_AUDIO:
        raise HTTPException(400, f"Audio must be one of {sorted(ALLOWED_AUDIO)}")
    if kind == "image" and ext not in (".png", ".jpg", ".jpeg", ".webp"):
        raise HTTPException(400, "Image must be png/jpg/webp")
    data = await file.read()
    if len(data) > 60 * 1024 * 1024:
        raise HTTPException(400, "File too large (60 MB max)")
    from ..services import permissions

    permissions.require_quota(db, tenancy.current(db), "storage_mb", len(data) / 1_048_576)
    p = media._store(data, kind, ext.lstrip("."))
    a = Asset(kind=kind, provider="upload", prompt=file.filename, path=media.rel(p), license=license.strip(),
              license_notes=license_notes, meta={"filename": file.filename})
    db.add(a)
    audit(db, "asset.upload", "asset", None, {"kind": kind, "license": license})
    db.commit()
    return {**to_dict(a), "url": media_url(a.path)}


@router.get("/media/{path:path}")
def serve_media(path: str, db: Session = Depends(get_db)):
    root = media.media_root().resolve()
    p = (root / path).resolve()
    if root not in p.parents or not p.is_file():
        raise HTTPException(404)
    if tenancy.current(db) is not None and not _owns_media(db, p.relative_to(root).as_posix()):
        raise HTTPException(404)
    return FileResponse(p)


def _owns_media(db: Session, rel: str) -> bool:
    """A media file is served only to the workspace whose record points at it (queries are workspace-scoped)."""
    from ..models import ClipProject

    checks = ((Asset, Asset.path), (Video, Video.path), (Video, Video.thumbnail_path),
              (ClipProject, ClipProject.source_path), (ClipProject, ClipProject.thumbnail_path),
              (ClipProject, ClipProject.preview))
    if any(db.query(model.id).filter(col == rel).first() for model, col in checks):
        return True
    # the workspace's own clip logo (AI Video Clipper → Brand logo)
    return (get_setting(db, "clipping_brand") or {}).get("logo_path") == rel


def _404():
    raise HTTPException(404, "Not found")
