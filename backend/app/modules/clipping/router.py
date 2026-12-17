"""Clipping Studio API: sources, analysis, clip candidates, edits, variations, renders, credits."""
from __future__ import annotations

import json
import re
import time
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ... import tenancy, worker
from ...db import get_db
from ...models import Clip, ClipProject, Job, Video
from ...security import audit
from ...services import billing, costs, credits, llm, media, permissions, plans
from . import live, render as clip_render, service as clipping, sources
from ...services.app_settings import get_setting
from ...routers.common import media_url, to_dict

router = APIRouter(prefix="/api")


def _404(what="Not found"):
    raise HTTPException(404, what)


def _credit_guard(fn):
    try:
        return fn()
    except credits.InsufficientCredits as e:
        raise HTTPException(402, {"insufficient_credits": True, "needed": e.needed, "balance": e.balance,
                                  "message": str(e)}) from e


# ---------------------------------------------------------------- serialisation
def _job_for(db: Session, kind: str, key: str, ident: int) -> dict | None:
    jobs = db.query(Job).filter(Job.kind == kind).order_by(Job.id.desc()).limit(60).all()
    j = next((x for x in jobs if (x.payload or {}).get(key) == ident), None)
    return {"id": j.id, "status": j.status, "progress": j.progress, "error": j.last_error} if j else None


def _clip_out(db: Session, c: Clip) -> dict:
    d = to_dict(c)
    v = db.get(Video, c.video_id) if c.video_id else None
    d["video"] = ({"id": v.id, "url": media_url(v.path), "thumbnail_url": media_url(v.thumbnail_path),
                   "duration_s": v.duration_s, "status": v.status, "validation": v.validation,
                   "edit_profile": v.edit_profile} if v else None)
    d["duration_s"] = round(c.end_s - c.start_s, 2)
    d["job"] = _job_for(db, "clip_render", "clip_id", c.id) if c.status in ("rendering", "failed") else None
    return d


def _project_out(db: Session, p: ClipProject, full: bool = False) -> dict:
    d = to_dict(p, exclude={"transcript", "signals"})
    ready_preview = p.preview not in (None, "pending", "failed")
    d["source_url_media"] = media_url(p.preview if ready_preview else p.source_path)
    d["preview_state"] = "ready" if ready_preview else p.preview  # None when the original plays as it is
    d["thumbnail_url"] = media_url(p.thumbnail_path)
    clips = db.query(Clip).filter(Clip.project_id == p.id).order_by(Clip.rank, Clip.id).all()
    d["clip_count"] = sum(1 for c in clips if c.variant_of is None and c.status != "discarded")
    d["rendered_count"] = sum(1 for c in clips if c.status == "rendered")
    d["analysis_credits"] = credits.analysis_cost(db, p.duration_s) if p.duration_s else None
    job_kind = "clip_ingest" if p.status == "ingesting" else "clip_analyse"
    d["job"] = _job_for(db, job_kind, "project_id", p.id) if p.status in ("ingesting", "analysing", "failed", "ready") else None
    if full:
        d["clips"] = [_clip_out(db, c) for c in clips]
        tr = p.transcript or {}
        d["transcript"] = {"engine": tr.get("engine"), "sentences": tr.get("sentences") or [],
                           "word_count": len(tr.get("words") or [])}
        sig = p.signals or {}
        z = ((sig.get("energy") or {}).get("z")) or []
        step = max(1, len(z) // 600)
        d["energy_curve"] = [round(sum(z[i:i + step]) / step, 2) for i in range(0, len(z), step)] if z else []
        d["energy_step_s"] = step * 0.1
        vis = sig.get("vision") or {}
        d["scene_cuts"] = vis.get("scene_cuts", [])[:2000]
    return d


# ---------------------------------------------------------------- projects
@router.get("/clipping/projects")
def list_projects(db: Session = Depends(get_db)):
    return [_project_out(db, p) for p in db.query(ClipProject).order_by(ClipProject.id.desc()).limit(200).all()]


@router.get("/clipping/projects/{pid}")
def get_project(pid: int, db: Session = Depends(get_db)):
    p = db.get(ClipProject, pid) or _404()
    return _project_out(db, p, full=True)


RIGHTS_MSG = "Confirm that you own this video or have permission to clip and repost it."


def _upload_cap(db: Session, size_hint: float = 0) -> int:
    """Bytes this workspace may upload now: the upload limit, and never more than its plan's free storage."""
    ws = tenancy.current(db)
    permissions.require_quota(db, ws, "clip_projects_per_month", 1)
    permissions.require_quota(db, ws, "storage_mb", size_hint / 1_048_576)
    cap = int(get_setting(db, "clipping")["max_upload_mb"]) * 1024 * 1024
    if ws is not None:
        room = (permissions.plan_limits(billing.effective_plan(db, ws))["storage_mb"]
                - permissions.storage_used_mb(db, ws)) * 1_048_576
        cap = int(max(0, min(cap, room)))
    return cap


def _project_from_file(db: Session, dest: Path, title: str, filename: str, size: int) -> dict:
    p = ClipProject(title=(title or Path(filename or "video").stem)[:300], source_type="upload",
                    rights_confirmed=True, status="ingesting", progress="Reading video")
    db.add(p)
    db.commit()
    try:
        clipping.finish_ingest(db, p, dest)
    except clipping.ClipError as e:
        p.status, p.error = "failed", str(e)
        db.commit()
        dest.unlink(missing_ok=True)
        raise HTTPException(400, str(e)) from e
    audit(db, "clip_project.upload", "clip_project", p.id, {"bytes": size, "duration_s": p.duration_s})
    db.commit()
    return _project_out(db, p)


@router.post("/clipping/projects/upload")
async def upload_source(file: UploadFile = File(...), title: str = Form(""), rights_confirmed: bool = Form(False),
                        db: Session = Depends(get_db)):
    if not rights_confirmed:
        raise HTTPException(400, RIGHTS_MSG)
    ext = Path(file.filename or "").suffix.lower()
    if ext not in clipping.VIDEO_EXT:
        raise HTTPException(400, f"Upload a video file ({', '.join(sorted(clipping.VIDEO_EXT))})")
    cap = _upload_cap(db, file.size or 0)
    dest = clipping.sources_dir() / f"{uuid.uuid4().hex}{ext}"
    size = 0
    with open(dest, "wb") as f:
        while chunk := await file.read(4 << 20):
            size += len(chunk)
            if size > cap:
                f.close()
                dest.unlink(missing_ok=True)
                raise HTTPException(413, f"File exceeds the {cap // (1024 * 1024)} MB you have room for "
                                         "(upload limit or your plan's storage)")
            f.write(chunk)
    return _project_from_file(db, dest, title, file.filename or "", size)


# ---------------------------------------------------------------- resumable uploads
# Large files go up in chunks (each request well under Cloudflare's 100 MB limit). The server keeps how much
# it has received, so after a dropped connection or a page reload the browser asks and carries on from there.
CHUNK = 8 * 1024 * 1024
STALE_S = 24 * 3600


def _uploads_dir() -> Path:
    d = clipping.sources_dir() / "uploads"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _session(db: Session, uid: str) -> tuple[dict, Path, Path]:
    if not re.fullmatch(r"[0-9a-f]{32}", uid):
        _404("Upload not found")
    meta, part = _uploads_dir() / f"{uid}.json", _uploads_dir() / f"{uid}.part"
    if not meta.exists():
        _404("Upload not found or expired. Start the upload again.")
    s = json.loads(meta.read_text(encoding="utf-8"))
    if s.get("workspace_id") != tenancy.current(db):
        _404("Upload not found")
    return s, meta, part


def _clean_stale() -> None:
    now = time.time()
    for f in _uploads_dir().glob("*.*"):
        if now - f.stat().st_mtime > STALE_S:
            f.unlink(missing_ok=True)


class UploadStart(BaseModel):
    filename: str = Field(min_length=1, max_length=300)
    size: int = Field(gt=0)
    title: str = Field(default="", max_length=300)
    rights_confirmed: bool = False


@router.post("/clipping/uploads")
def start_upload(body: UploadStart, db: Session = Depends(get_db)):
    if not body.rights_confirmed:
        raise HTTPException(400, RIGHTS_MSG)
    ext = Path(body.filename).suffix.lower()
    if ext not in clipping.VIDEO_EXT:
        raise HTTPException(400, f"Upload a video file ({', '.join(sorted(clipping.VIDEO_EXT))})")
    cap = _upload_cap(db)  # size is compared below, with a clearer message than the storage check gives
    if body.size > cap:
        limit = int(get_setting(db, "clipping")["max_upload_mb"])
        raise HTTPException(413, f"This file is {body.size / 1e9:.1f} GB. You can upload up to "
                                 f"{cap / 1e9:.1f} GB right now" + (" (your plan's free storage)." if cap < limit * 1048576 else "."))
    _clean_stale()
    uid = uuid.uuid4().hex
    s = {"id": uid, "workspace_id": tenancy.current(db), "filename": body.filename[:300], "ext": ext,
         "size": body.size, "title": body.title, "received": 0, "created": time.time()}
    (_uploads_dir() / f"{uid}.json").write_text(json.dumps(s), encoding="utf-8")
    (_uploads_dir() / f"{uid}.part").touch()
    return {"upload_id": uid, "received": 0, "chunk_size": CHUNK, "size": body.size}


@router.get("/clipping/uploads/{uid}")
def upload_status(uid: str, db: Session = Depends(get_db)):
    s, _, part = _session(db, uid)
    return {"upload_id": uid, "received": part.stat().st_size if part.exists() else 0, "size": s["size"],
            "chunk_size": CHUNK}


@router.put("/clipping/uploads/{uid}")
async def upload_chunk(uid: str, offset: int, request: Request, db: Session = Depends(get_db)):
    s, meta, part = _session(db, uid)
    have = part.stat().st_size if part.exists() else 0
    if offset != have:  # the browser is out of step (e.g. a retried chunk that already arrived): say where we are
        return {"received": have, "size": s["size"], "resync": True}
    got = 0
    with open(part, "ab") as f:
        async for chunk in request.stream():
            got += len(chunk)
            if got > 2 * CHUNK or have + got > s["size"]:
                f.truncate(have)
                raise HTTPException(413, "Chunk too large")
            f.write(chunk)
    meta.touch()
    return {"received": have + got, "size": s["size"]}


@router.post("/clipping/uploads/{uid}/complete")
def complete_upload(uid: str, db: Session = Depends(get_db)):
    s, meta, part = _session(db, uid)
    have = part.stat().st_size if part.exists() else 0
    if have != s["size"]:
        raise HTTPException(409, f"Upload incomplete: {have} of {s['size']} bytes received")
    dest = clipping.sources_dir() / f"{uid}{s['ext']}"
    part.replace(dest)
    meta.unlink(missing_ok=True)
    return _project_from_file(db, dest, s.get("title", ""), s["filename"], s["size"])


@router.delete("/clipping/uploads/{uid}")
def cancel_upload(uid: str, db: Session = Depends(get_db)):
    _, meta, part = _session(db, uid)
    part.unlink(missing_ok=True)
    meta.unlink(missing_ok=True)
    return {"ok": True}


@router.get("/clipping/link-info")
def link_info(url: str):
    """What a pasted link is. Platform links come back with an export guide; nothing is downloaded."""
    return sources.link_info(url[:1000])


class LinkIn(BaseModel):
    url: str = Field(min_length=8, max_length=1000)
    title: str = Field(default="", max_length=300)
    rights_confirmed: bool = False


@router.post("/clipping/projects/link")
def link_source(body: LinkIn, db: Session = Depends(get_db)):
    if not body.rights_confirmed:
        raise HTTPException(400, RIGHTS_MSG)
    try:
        url = clipping.check_url(body.url)
    except clipping.ClipError as e:
        raise HTTPException(400, str(e)) from e
    permissions.require_quota(db, tenancy.current(db), "clip_projects_per_month", 1)
    permissions.require_quota(db, tenancy.current(db), "storage_mb", 1)
    name = Path(url.split("?")[0]).stem or "Linked video"
    p = ClipProject(title=(body.title or name)[:300], source_type="url", source_url=url, rights_confirmed=True,
                    status="ingesting", progress="Queued for download")
    db.add(p)
    db.commit()
    worker.enqueue(db, "clip_ingest", {"project_id": p.id}, max_attempts=1)
    audit(db, "clip_project.link", "clip_project", p.id, {"host": url.split("/")[2]})
    db.commit()
    return _project_out(db, p)


class ProjectPatch(BaseModel):
    title: str | None = Field(default=None, max_length=300)


@router.patch("/clipping/projects/{pid}")
def patch_project(pid: int, body: ProjectPatch, db: Session = Depends(get_db)):
    p = db.get(ClipProject, pid) or _404()
    if body.title:
        p.title = body.title
    db.commit()
    return _project_out(db, p)


@router.delete("/clipping/projects/{pid}")
def delete_project(pid: int, db: Session = Depends(get_db)):
    """Deletes the source file, analysis and un-rendered candidates. Rendered clips stay in the Content Library."""
    p = db.get(ClipProject, pid) or _404()
    if p.status in ("ingesting", "analysing"):
        raise HTTPException(409, "Wait for the current job to finish")
    clipping.delete_preview(p)
    if p.source_path:
        src = media.abs_path(p.source_path)
        src.unlink(missing_ok=True)
        src.with_suffix(".jpg").unlink(missing_ok=True)
    kept = 0
    for c in db.query(Clip).filter(Clip.project_id == p.id).all():
        if c.video_id:
            kept += 1
        db.delete(c)
    db.delete(p)
    audit(db, "clip_project.delete", "clip_project", pid, {"rendered_kept": kept})
    db.commit()
    return {"ok": True, "rendered_videos_kept": kept}


class AnalyseIn(BaseModel):
    use_ai: bool = False
    confirmed: bool = False
    rescore: bool = False  # reuse the stored transcript/signals: new settings, no re-transcription, no credits
    min_len: float | None = Field(default=None, ge=8, le=120)
    max_len: float | None = Field(default=None, ge=12, le=180)
    max_clips: int | None = Field(default=None, ge=1, le=20)
    min_score: float | None = Field(default=None, ge=0, le=95)


@router.get("/clipping/projects/{pid}/estimate")
def analyse_estimate(pid: int, use_ai: bool = False, db: Session = Depends(get_db)):
    p = db.get(ClipProject, pid) or _404()
    cfg = get_setting(db, "clipping")
    ai_usd = clipping.ai_estimate(db, int(cfg["max_clips"]) + 4) if use_ai else 0.0
    return {"credits": credits.analysis_cost(db, p.duration_s or 0), "balance": credits.balance(db),
            "ai_available": llm.available(db), "ai_reason": None if llm.available(db) else llm.offline_reason(db),
            "ai_usd": round(ai_usd, 4), "ai_credits": plans.credits_for_usd(db, ai_usd) if ai_usd else 0,
            "whisper_model": cfg["whisper_model"],
            "whisper_installed": bool(clipping.clip_signals.whisper_model_path(cfg["whisper_model"])),
            "minutes": round((p.duration_s or 0) / 60, 1), "defaults": {k: cfg[k] for k in ("min_len", "max_len", "max_clips", "min_score")}}


@router.post("/clipping/projects/{pid}/analyse")
def analyse(pid: int, body: AnalyseIn, db: Session = Depends(get_db)):
    p = db.get(ClipProject, pid) or _404()
    if p.status not in ("ready", "analysed", "failed") or not p.source_path:
        raise HTTPException(409, f"Project is {p.status}; it can't be analysed right now")
    settings = {k: v for k, v in body.model_dump().items() if k in ("min_len", "max_len", "max_clips", "min_score") and v is not None}
    if settings.get("min_len") and settings.get("max_len") and settings["min_len"] >= settings["max_len"]:
        raise HTTPException(400, "Minimum length must be below maximum length")
    use_ai = body.use_ai and llm.available(db)
    if use_ai:
        cfg = get_setting(db, "clipping")
        costs.guard(db, clipping.ai_estimate(db, int(settings.get("max_clips", cfg["max_clips"])) + 4),
                    "Claude ranks clip candidates and writes titles", confirmed=body.confirmed)
    rescore = body.rescore and bool(p.transcript and p.signals)
    amount = 0.0 if rescore else credits.analysis_cost(db, p.duration_s or 0)
    if amount:
        _credit_guard(lambda: credits.charge(db, amount, "analysis", f"Analyse “{p.title[:60]}” ({(p.duration_s or 0) / 60:.1f} min)",
                                             "clip_project", p.id))
    p.settings = {**settings, "use_ai": use_ai}
    p.status, p.progress, p.error = "analysing", "Queued", None
    p.credits_charged = (p.credits_charged or 0) + amount
    db.commit()
    worker.enqueue(db, "clip_analyse", {"project_id": p.id, "credits": amount, "rescore": rescore,
                                        "confirmed_ai": body.confirmed or use_ai}, max_attempts=1)
    return _project_out(db, p)


# ---------------------------------------------------------------- clips
EDIT_KEYS = {
    "reframe": {"auto", "track", "center", "fit"}, "caption_style": {"pop", "clean", "karaoke", "none"},
    "caption_position": {"lower", "middle"}, "grade": {"natural", "vivid", "cinematic"},
    "aspect": {"9:16", "1:1", "16:9"}, "quality": {"720p", "1080p"},
    "logo_position": {"top-left", "top-right", "bottom-left", "bottom-right"},
    "caption_font": {"", "Arial Black", "Bahnschrift", "Segoe UI Black", "Impact", "Verdana", "Georgia", "Consolas"},
}
EDIT_BOOLS = {"highlight_keywords", "remove_silence", "remove_fillers", "zoom_cuts", "hook_overlay", "progress_bar", "logo"}
EDIT_RANGES = {"caption_scale": (0.7, 1.4), "logo_size": (0.06, 0.35), "logo_opacity": (0.2, 1.0)}
HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")


class ClipPatch(BaseModel):
    title: str | None = Field(default=None, max_length=300)
    description: str | None = Field(default=None, max_length=2000)
    hashtags: list[str] | None = None
    hook_text: str | None = Field(default=None, max_length=120)
    start_s: float | None = Field(default=None, ge=0)
    end_s: float | None = Field(default=None, ge=0)
    edit: dict | None = None
    status: str | None = Field(default=None, pattern="^(candidate|discarded)$")


@router.patch("/clipping/clips/{cid}")
def patch_clip(cid: int, body: ClipPatch, db: Session = Depends(get_db)):
    c = db.get(Clip, cid) or _404()
    p = db.get(ClipProject, c.project_id)
    if body.title is not None:
        c.title = body.title
    if body.description is not None:
        c.description = body.description
    if body.hashtags is not None:
        c.hashtags = [("#" + h.lstrip("#")).replace(" ", "") for h in body.hashtags if h.strip("# ")][:10]
    if body.hook_text is not None:
        c.hook_text = body.hook_text
    if any(x is not None for x in (body.title, body.description, body.hashtags, body.hook_text)):
        c.copy_source = "user"
    if body.start_s is not None or body.end_s is not None:
        a = body.start_s if body.start_s is not None else c.start_s
        b = body.end_s if body.end_s is not None else c.end_s
        if b - a < 3 or b - a > 180 or b > (p.duration_s or 1e9) + 0.5:
            raise HTTPException(400, "A clip must be 3–180 s long and inside the source video")
        c.start_s, c.end_s = round(a, 3), round(b, 3)
        words = (p.transcript or {}).get("words") or []
        c.transcript_text = " ".join(w["w"] for w in words if w["s"] >= a - 0.05 and w["e"] <= b + 0.05)
    if body.edit:
        e = {**clipping.DEFAULT_EDIT, **(c.edit or {})}
        for k, v in body.edit.items():
            if k in EDIT_KEYS:
                if v not in EDIT_KEYS[k]:
                    raise HTTPException(400, f"{k} must be one of {sorted(EDIT_KEYS[k])}")
                e[k] = v
            elif k in EDIT_BOOLS:
                e[k] = bool(v)
            elif k == "max_pause":
                e[k] = max(0.15, min(1.5, float(v)))
            elif k in ("trim_start", "trim_end"):
                e[k] = max(-15.0, min(15.0, float(v)))
            elif k == "hook_text":
                e[k] = str(v)[:120]
            elif k in EDIT_RANGES:
                lo, hi = EDIT_RANGES[k]
                e[k] = round(max(lo, min(hi, float(v))), 3)
            elif k in ("caption_color", "caption_highlight"):
                if not HEX.match(str(v)):
                    raise HTTPException(400, f"{k} must be a colour like #FFCC00")
                e[k] = str(v).upper()
        if e.get("logo") and not (c.edit or {}).get("logo"):
            permissions.require_feature(db, tenancy.current(db), "clipping_brand")
        if e.get("logo") and not brand_logo(db):
            raise HTTPException(400, "Upload your logo first (Brand logo, above the editor)")
        c.edit = e
    if body.status:
        c.status = body.status
    db.commit()
    return _clip_out(db, c)


@router.post("/clipping/clips/{cid}/variations")
def variations(cid: int, db: Session = Depends(get_db)):
    c = db.get(Clip, cid) or _404()
    if c.variant_of:
        raise HTTPException(400, "Make variations from the original clip")
    out = clipping.make_variations(db, c)
    return [_clip_out(db, x) for x in out]


@router.get("/clipping/clips/{cid}/plan")
def clip_plan(cid: int, db: Session = Depends(get_db)):
    c = db.get(Clip, cid) or _404()
    p = db.get(ClipProject, c.project_id)
    try:
        plan = clip_render.plan_segments(p, c)
    except clip_render.ClipRenderError as e:
        raise HTTPException(400, str(e)) from e
    a, b = plan["window"]
    return {"output_s": plan["output_s"], "removed_s": plan["removed_s"], "jump_cuts": plan["jump_cuts"],
            "removed_fillers": plan["removed_fillers"], "window": plan["window"],
            "reframe": clip_render.choose_reframe(p, c.edit or {}, a, b),
            "credits": credits.render_cost(db, plan["output_s"]), "balance": credits.balance(db)}


@router.post("/clipping/clips/{cid}/render")
def render(cid: int, db: Session = Depends(get_db)):
    c = db.get(Clip, cid) or _404()
    if c.status == "rendering":
        raise HTTPException(409, "Already rendering")
    p = db.get(ClipProject, c.project_id)
    try:
        plan = clip_render.plan_segments(p, c)
    except clip_render.ClipRenderError as e:
        raise HTTPException(400, str(e)) from e
    amount = credits.render_cost(db, plan["output_s"])
    if (c.edit or {}).get("logo"):
        permissions.require_feature(db, tenancy.current(db), "clipping_brand")
    permissions.require_quota(db, tenancy.current(db), "renders_per_month", 1)
    permissions.require_quota(db, tenancy.current(db), "storage_mb", 1)
    _credit_guard(lambda: credits.charge(db, amount, "clip_render", f"Render clip “{(c.title or '')[:50]}” "
                                         f"({plan['output_s']:.0f}s)", "clip", c.id))
    c.status, c.error = "rendering", None
    db.commit()
    worker.enqueue(db, "clip_render", {"project_id": p.id, "clip_id": c.id, "credits": amount}, max_attempts=1)
    return _clip_out(db, c)


@router.get("/clipping/clips/{cid}/words")
def clip_words(cid: int, pad: float = 8.0, db: Session = Depends(get_db)):
    """The timeline around the clip: words and the audio energy curve (for the editor's trim handles)."""
    c = db.get(Clip, cid) or _404()
    p = db.get(ClipProject, c.project_id)
    pad = max(2.0, min(pad, 60.0))
    words = (p.transcript or {}).get("words") or []
    a, b = max(0.0, c.start_s - pad), min(p.duration_s or (c.end_s + pad), c.end_s + pad)
    en = (p.signals or {}).get("energy") or {}
    hop, z = float(en.get("hop") or 0.1), en.get("z") or []
    i0, i1 = int(a / hop), int(b / hop) + 1
    sl = z[i0:i1]
    step = max(1, len(sl) // 400)
    curve = [round(sum(sl[i:i + step]) / len(sl[i:i + step]), 2) for i in range(0, len(sl), step)]
    return {"start_s": c.start_s, "end_s": c.end_s, "window": [round(a, 2), round(b, 2)],
            "energy": curve, "energy_step_s": round(hop * step, 3),
            "scene_cuts": [t for t in ((p.signals or {}).get("vision") or {}).get("scene_cuts", []) if a <= t <= b],
            "words": [{"w": w["w"], "s": w["s"], "e": w["e"]} for w in words if a <= w["s"] <= b]}


@router.delete("/clipping/clips/{cid}")
def delete_clip(cid: int, db: Session = Depends(get_db)):
    c = db.get(Clip, cid) or _404()
    if c.status == "rendering":
        raise HTTPException(409, "Wait for the render to finish")
    db.delete(c)
    db.commit()
    return {"ok": True}



# ---------------------------------------------------------------- sources & live streams
@router.get("/clipping/sources")
def list_sources(db: Session = Depends(get_db)):
    """Every import source, whether it works here, and the official way to export where it doesn't."""
    return sources.catalogue(db)


class LiveIn(BaseModel):
    url: str = Field(min_length=8, max_length=1000)
    title: str = Field(default="", max_length=300)
    rights_confirmed: bool = False


@router.post("/clipping/live")
def start_live(body: LiveIn, db: Session = Depends(get_db)):
    if not body.rights_confirmed:
        raise HTTPException(400, "Confirm that you own this stream or are authorised to record and clip it.")
    try:
        sources.require(db, "hls")
        url = sources.check_public_url(body.url)
        if not sources.is_hls(url):
            raise sources.SourceError("Live recording needs an HLS stream link ending in .m3u8")
        h = live.Hls()
        try:
            murl, text = h.media_playlist(url)
        finally:
            h.close()
        if live.parse_media(text, murl)["ended"]:
            raise sources.SourceError("This stream has already ended. Add it as a link to import the recording.")
    except sources.SourceError as e:
        raise HTTPException(400, str(e)) from e
    except Exception as e:  # noqa: BLE001 - network errors reaching the stream
        raise HTTPException(400, f"Could not open the stream: {str(e)[:200]}") from e
    ws = tenancy.current(db)
    permissions.require_quota(db, ws, "clip_projects_per_month", 1)
    permissions.require_quota(db, ws, "storage_mb", 50)
    need = credits.analysis_cost(db, 60)
    if credits.balance(db) < need:
        raise HTTPException(402, {"insufficient_credits": True, "needed": need, "balance": credits.balance(db),
                                  "message": f"Live clipping uses {need:g} credits per minute recorded. Top up first."})
    p = ClipProject(title=(body.title or "Live stream")[:300], source_type="live", source_url=url,
                    rights_confirmed=True, status="recording", progress="Connecting to the stream")
    db.add(p)
    db.commit()
    try:
        live.start(db, p)
    except live.LiveError as e:
        db.delete(p)
        db.commit()
        raise HTTPException(409, str(e)) from e
    audit(db, "clip_project.live_start", "clip_project", p.id, {"host": url.split("/")[2]})
    db.commit()
    return _project_out(db, p)


@router.post("/clipping/projects/{pid}/live/stop")
def stop_live(pid: int, db: Session = Depends(get_db)):
    p = db.get(ClipProject, pid) or _404()
    if p.status != "recording":
        raise HTTPException(409, "This source isn't recording")
    if not live.request_stop(pid):
        # the recorder thread is gone (e.g. after a restart): finish what was recorded
        import threading

        threading.Thread(target=live._finish_only, args=(pid, tenancy.current(db), "Stopped by you"), daemon=True).start()
    p.progress = "Stopping · finishing the recording"
    db.commit()
    return _project_out(db, p)


@router.post("/clipping/projects/{pid}/markers/{idx}/clip")
def clip_from_marker(pid: int, idx: int, db: Session = Depends(get_db)):
    """Turn a live highlight marker into an editable clip (free: the transcript was made while recording)."""
    p = db.get(ClipProject, pid) or _404()
    markers = (p.live or {}).get("markers") or []
    if not (0 <= idx < len(markers)):
        _404("Highlight not found")
    if p.status not in ("ready", "analysed") or not p.source_path:
        raise HTTPException(409, "Clips can be made once the recording has finished")
    m = markers[idx]
    words = (p.transcript or {}).get("words") or []
    a = clipping._snap(words, float(m["t"]), "start")
    b = clipping._snap(words, float(m["end"]), "end")
    b = min(b, p.duration_s or b)
    if b - a < 5:
        a, b = max(0.0, a - 5), min(p.duration_s or b + 5, b + 5)
    text = " ".join(w["w"] for w in words if w["s"] >= a - 0.05 and w["e"] <= b + 0.05)
    hook = clipping.clip_moments._hook_text(text) if text else (m.get("title") or "Live highlight")
    c = Clip(project_id=p.id, rank=0, start_s=round(a, 3), end_s=round(b, 3), score=float(m.get("score") or 0),
             reasons=m.get("reasons") or [], moment_type=m.get("type") or "Highlight", transcript_text=text,
             keywords=[], hook_text=hook[:300], title=(m.get("title") or hook)[:300], description=text[:300],
             hashtags=[], copy_source="rules", edit=dict(clipping.DEFAULT_EDIT), variant_label="From live highlight")
    db.add(c)
    db.commit()
    return _clip_out(db, c)


# ---------------------------------------------------------------- brand logo (workspace)
LOGO_EXT = {".png", ".jpg", ".jpeg", ".webp"}


def brand_logo(db: Session) -> str | None:
    rel = (get_setting(db, "clipping_brand") or {}).get("logo_path")
    return rel if rel and media.abs_path(rel).exists() else None


@router.get("/clipping/brand")
def get_brand(db: Session = Depends(get_db)):
    rel = brand_logo(db)
    return {"logo_url": media_url(rel) if rel else None}


@router.post("/clipping/brand/logo")
async def upload_logo(file: UploadFile = File(...), db: Session = Depends(get_db)):
    import cv2
    import numpy as np

    ext = Path(file.filename or "").suffix.lower()
    if ext not in LOGO_EXT:
        raise HTTPException(400, "Upload a PNG, JPG or WebP logo (PNG with transparency works best)")
    data = await file.read(2 * 1024 * 1024 + 1)
    if len(data) > 2 * 1024 * 1024:
        raise HTTPException(413, "The logo must be 2 MB or smaller")
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)
    if img is None or img.shape[0] < 16 or img.shape[1] < 16:
        raise HTTPException(400, "That file isn't a readable image")
    d = media.media_root() / "brand"
    d.mkdir(parents=True, exist_ok=True)
    out = d / f"logo_{uuid.uuid4().hex[:10]}.png"
    cv2.imwrite(str(out), img)  # re-encoded: only pixels are kept
    from ...services.app_settings import update_setting

    old = brand_logo(db)
    update_setting(db, "clipping_brand", {"logo_path": media.rel(out)})
    if old and old != media.rel(out):
        media.abs_path(old).unlink(missing_ok=True)
    audit(db, "clipping.brand_logo", "setting", None, {"w": int(img.shape[1]), "h": int(img.shape[0])})
    db.commit()
    return {"logo_url": media_url(media.rel(out))}


@router.delete("/clipping/brand/logo")
def delete_logo(db: Session = Depends(get_db)):
    from ...services.app_settings import update_setting

    old = brand_logo(db)
    update_setting(db, "clipping_brand", {"logo_path": None})
    if old:
        media.abs_path(old).unlink(missing_ok=True)
    db.commit()
    return {"logo_url": None}
