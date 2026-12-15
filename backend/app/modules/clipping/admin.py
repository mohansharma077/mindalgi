"""Admin → Clipping: jobs, failures, usage, AI cost, storage, sources and live-recorder limits.

Platform admins only (the shared `platform_admin` check, which also unscopes the session so every workspace
is visible). API keys are not here: they stay in Admin → Integrations.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import timedelta
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from ...db import get_db
from ...deps import platform_admin, platform_permission
from ...models import CreditEntry, Job, UsageRecord, User, Video, Workspace, utcnow
from ...security import audit
from ...services import credits, media
from ...services.app_settings import get_setting, update_setting
from . import live, sources
from .models import Clip, ClipProject

router = APIRouter(prefix="/api/admin/clipping", dependencies=[Depends(platform_admin)])
KINDS = ("clip_ingest", "clip_analyse", "clip_render")
CREDIT_KINDS = ("analysis", "clip_render")


def _ws_names(db: Session, ids) -> dict[int, str]:
    ids = {i for i in ids if i is not None}
    return {w.id: w.name for w in db.query(Workspace).filter(Workspace.id.in_(ids))} if ids else {}


def _size_mb(rel: str | None) -> float:
    if not rel:
        return 0.0
    try:
        return media.abs_path(rel).stat().st_size / 1_048_576
    except (OSError, ValueError):
        return 0.0


@router.get("/overview")
def overview(days: int = 30, db: Session = Depends(get_db)):
    since = utcnow() - timedelta(days=max(1, min(days, 365)))
    projects = db.query(ClipProject).all()
    clips = db.query(Clip.status, func.count()).group_by(Clip.status).all()
    jobs = db.query(Job.kind, Job.status, func.count()).filter(Job.kind.in_(KINDS)).group_by(Job.kind, Job.status).all()
    # charges minus the refunds for failed or cancelled clipping work
    spent = db.query(CreditEntry.workspace_id, CreditEntry.kind, CreditEntry.ref_type, func.sum(CreditEntry.delta)) \
        .filter(CreditEntry.created_at >= since,
                CreditEntry.kind.in_(CREDIT_KINDS) | ((CreditEntry.kind == "refund")
                                                      & CreditEntry.ref_type.in_(("clip", "clip_project")))) \
        .group_by(CreditEntry.workspace_id, CreditEntry.kind, CreditEntry.ref_type).all()
    ai = db.query(UsageRecord.workspace_id, func.sum(UsageRecord.cost_usd), func.count()) \
        .filter(UsageRecord.at >= since, UsageRecord.operation == "clip_rank", UsageRecord.mocked.is_(False)) \
        .group_by(UsageRecord.workspace_id).all()

    per_ws: dict[int, dict] = defaultdict(lambda: {"sources": 0, "source_mb": 0.0, "clip_mb": 0.0, "minutes": 0.0,
                                                   "credits_analysis": 0.0, "credits_render": 0.0, "ai_usd": 0.0,
                                                   "ai_calls": 0, "renders": 0})
    by_status: dict[str, int] = defaultdict(int)
    for p in projects:
        by_status[p.status] += 1
        w = per_ws[p.workspace_id]
        w["sources"] += 1
        w["source_mb"] += _size_mb(p.source_path)
        w["minutes"] += (p.duration_s or 0) / 60
    for v in db.query(Video).filter(Video.source == "clip"):
        per_ws[v.workspace_id]["clip_mb"] += (v.size_bytes or 0) / 1_048_576
        per_ws[v.workspace_id]["renders"] += 1
    for ws, kind, ref_type, amt in spent:
        render = kind == "clip_render" or (kind == "refund" and ref_type == "clip")
        per_ws[ws]["credits_render" if render else "credits_analysis"] += -(amt or 0)
    for ws, usd, n in ai:
        per_ws[ws]["ai_usd"] += usd or 0
        per_ws[ws]["ai_calls"] += n
    names = _ws_names(db, per_ws)
    rows = sorted(({"workspace_id": k, "workspace": names.get(k, f"#{k}"),
                    **{x: round(y, 2) if isinstance(y, float) else y for x, y in v.items()}}
                   for k, v in per_ws.items()), key=lambda r: -(r["source_mb"] + r["clip_mb"]))
    failed_imports = [p for p in projects if p.status == "failed"][-20:]
    failed_exports = db.query(Clip).filter(Clip.status == "failed").order_by(Clip.id.desc()).limit(20).all()
    names |= _ws_names(db, [c.workspace_id for c in failed_exports] + [p.workspace_id for p in failed_imports])
    return {
        "days": days,
        "sources_by_status": dict(by_status),
        "clips_by_status": {s: n for s, n in clips},
        "jobs": [{"kind": k, "status": s, "count": n} for k, s, n in jobs],
        "live_running": live.running(),
        "totals": {
            "sources": len(projects),
            "source_minutes": round(sum((p.duration_s or 0) for p in projects) / 60, 1),
            "storage_mb": round(sum(r["source_mb"] + r["clip_mb"] for r in rows), 1),
            "credits_used": round(sum(r["credits_analysis"] + r["credits_render"] for r in rows), 2),
            "ai_cost_usd": round(sum(r["ai_usd"] for r in rows), 4),
        },
        "workspaces": rows[:100],
        "failed_imports": [{"id": p.id, "title": p.title, "workspace": names.get(p.workspace_id), "source_type": p.source_type,
                            "error": p.error, "updated_at": p.updated_at.isoformat() if p.updated_at else None}
                           for p in reversed(failed_imports)],
        "failed_exports": [{"id": c.id, "project_id": c.project_id, "title": c.title, "workspace": names.get(c.workspace_id),
                            "error": c.error, "updated_at": c.updated_at.isoformat() if c.updated_at else None}
                           for c in failed_exports],
    }


@router.get("/jobs")
def jobs(status: str | None = None, kind: str | None = None, limit: int = 100, db: Session = Depends(get_db)):
    q = db.query(Job).filter(Job.kind.in_(KINDS))
    if status:
        q = q.filter(Job.status == status)
    if kind in KINDS:
        q = q.filter(Job.kind == kind)
    rows = q.order_by(Job.id.desc()).limit(max(1, min(limit, 500))).all()
    names = _ws_names(db, [j.workspace_id for j in rows])
    pids = {(j.payload or {}).get("project_id") for j in rows}
    titles = {p.id: p.title for p in db.query(ClipProject).filter(ClipProject.id.in_(pids))} if pids else {}
    return [{"id": j.id, "kind": j.kind, "status": j.status, "attempts": j.attempts, "progress": j.progress,
             "error": j.last_error, "workspace": names.get(j.workspace_id, f"#{j.workspace_id}"),
             "project_id": (j.payload or {}).get("project_id"), "clip_id": (j.payload or {}).get("clip_id"),
             "title": titles.get((j.payload or {}).get("project_id")), "credits": (j.payload or {}).get("credits", 0),
             "created_at": j.created_at.isoformat() if j.created_at else None,
             "updated_at": j.updated_at.isoformat() if j.updated_at else None} for j in rows]


def _job(db: Session, jid: int) -> Job:
    j = db.get(Job, jid)
    if not j or j.kind not in KINDS:
        raise HTTPException(404, "Job not found")
    return j


@router.post("/jobs/{jid}/retry")
def retry(jid: int, db: Session = Depends(get_db), me: User = Depends(platform_admin)):
    """Run a failed job again. Its credits were refunded when it failed, so they are charged again first."""
    j = _job(db, jid)
    if j.status != "failed":
        raise HTTPException(409, "Only failed jobs can be retried")
    p = j.payload or {}
    project = db.get(ClipProject, p.get("project_id"))
    clip = db.get(Clip, p["clip_id"]) if p.get("clip_id") else None
    if not project or (j.kind == "clip_render" and not clip):
        raise HTTPException(409, "The source or clip for this job was deleted")
    if j.kind != "clip_ingest" and not project.source_path:
        raise HTTPException(409, "The source video is missing; the import has to be redone")
    amount = float(p.get("credits") or 0)
    if amount:
        try:
            credits.charge(db, amount, "clip_render" if j.kind == "clip_render" else "analysis",
                           f"Retry: {j.kind.replace('_', ' ')} (by admin)", "clip" if clip else "clip_project",
                           clip.id if clip else project.id, workspace_id=j.workspace_id)
        except credits.InsufficientCredits as e:
            raise HTTPException(402, f"The workspace can't pay for the retry: {e}") from e
    if j.kind == "clip_ingest":
        project.status, project.progress, project.error = "ingesting", "Queued again", None
    elif j.kind == "clip_analyse":
        project.status, project.progress, project.error = "analysing", "Queued again", None
    else:
        clip.status, clip.error = "rendering", None
    j.status, j.attempts, j.last_error, j.run_after, j.progress = "queued", 0, None, utcnow(), "Queued again by admin"
    audit(db, "admin.clip_job_retry", "job", j.id, {"kind": j.kind, "credits": amount}, actor=f"user:{me.id}")
    db.commit()
    from ... import worker

    worker.kick()
    return {"ok": True}


@router.post("/jobs/{jid}/cancel")
def cancel(jid: int, db: Session = Depends(get_db), me: User = Depends(platform_admin)):
    j = _job(db, jid)
    if j.status != "queued":
        raise HTTPException(409, "Only queued jobs can be cancelled (a running job finishes or fails on its own)")
    p = j.payload or {}
    j.status, j.last_error = "failed", "Cancelled by an administrator"
    project = db.get(ClipProject, p.get("project_id"))
    if j.kind == "clip_render" and (clip := db.get(Clip, p.get("clip_id"))):
        clip.status, clip.error = "failed", "Render cancelled by an administrator"
    elif project:
        project.status = "ready" if (project.source_path and j.kind == "clip_analyse") else "failed"
        project.error, project.progress = "Cancelled by an administrator", "Cancelled"
    if float(p.get("credits") or 0) and project:
        credits.refund(db, float(p["credits"]), f"Refund: {j.kind.replace('_', ' ')} cancelled",
                       "clip" if j.kind == "clip_render" else "clip_project", p.get("clip_id") or project.id,
                       workspace_id=j.workspace_id)
    audit(db, "admin.clip_job_cancel", "job", j.id, {"kind": j.kind}, actor=f"user:{me.id}")
    db.commit()
    return {"ok": True}


@router.post("/live/{pid}/stop")
def stop_live(pid: int, db: Session = Depends(get_db), me: User = Depends(platform_admin)):
    p = db.get(ClipProject, pid)
    if not p or p.status != "recording":
        raise HTTPException(409, "That source isn't recording")
    live.request_stop(pid)
    audit(db, "admin.clip_live_stop", "clip_project", pid, actor=f"user:{me.id}")
    db.commit()
    return {"ok": True}


@router.get("/live")
def live_list(db: Session = Depends(get_db)):
    rows = db.query(ClipProject).filter(ClipProject.source_type == "live").order_by(ClipProject.id.desc()).limit(50).all()
    names = _ws_names(db, [p.workspace_id for p in rows])
    return [{"id": p.id, "title": p.title, "workspace": names.get(p.workspace_id), "status": p.status,
             "progress": p.progress, "recorded_s": (p.live or {}).get("recorded_s"),
             "markers": len((p.live or {}).get("markers") or []), "ended_reason": (p.live or {}).get("ended_reason"),
             "host": (p.source_url or "").split("/")[2] if p.source_url and "//" in p.source_url else None}
            for p in rows]


@router.get("/settings")
def get_settings(db: Session = Depends(get_db)):
    return {"platform": get_setting(db, "clipping_platform"), "sources": sources.catalogue(db),
            "defaults": get_setting(db, "clipping")}


class SettingsIn(BaseModel):
    sources: dict[str, bool] | None = None
    live_max_concurrent: int | None = Field(default=None, ge=0, le=20)
    live_segment_s: int | None = Field(default=None, ge=30, le=300)


@router.put("/settings")
def put_settings(body: SettingsIn, db: Session = Depends(get_db),
                 me: User = Depends(platform_permission("platform.settings"))):
    cur = get_setting(db, "clipping_platform")
    if body.sources is not None:
        avail = {s["key"] for s in sources.SOURCES if s["status"] == "available"}
        bad = set(body.sources) - avail
        if bad:
            raise HTTPException(400, f"These sources can't be switched on: {', '.join(sorted(bad))}")
        cur["sources"] = {**(cur.get("sources") or {}), **body.sources}
    for k in ("live_max_concurrent", "live_segment_s"):
        if getattr(body, k) is not None:
            cur[k] = getattr(body, k)
    update_setting(db, "clipping_platform", cur)
    audit(db, "admin.clipping_settings", "setting", None, body.model_dump(exclude_none=True), actor=f"user:{me.id}")
    db.commit()
    return get_settings(db)
