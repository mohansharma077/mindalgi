"""In-process background worker: durable DB job queue + scheduler ticks.

Jobs survive restarts (they live in the `jobs` table). A job that crashes mid-run is
re-queued on startup. Redis/Celery can replace this later without touching services.
"""
from __future__ import annotations

import logging
import threading
import time
import traceback
from datetime import timedelta

from . import tenancy
from .config import get_settings
from .db import SessionLocal
from .models import Job, Notification, Publication, Video, Workspace, utcnow

log = logging.getLogger("mindalgi.worker")
_stop = threading.Event()
_thread: threading.Thread | None = None
_last: dict[str, float] = {}
_job_lock = threading.Lock()  # one job at a time (renders are CPU heavy)


SYSTEM_KINDS = {"publish", "sync_analytics", "strategy_refresh", "clip_preview"}  # not counted against plan job slots


def check_capacity(db, n: int = 1) -> int:
    """Raise PlanLimit if the workspace already has its plan's number of active jobs. Returns its priority."""
    ws = tenancy.current(db)
    if ws is None:
        return 0
    from .services import billing
    from .services.costs import PlanLimit

    plan = billing.effective_plan(db, ws)
    active = db.query(Job).filter(Job.status.in_(["queued", "running"]), Job.kind.notin_(SYSTEM_KINDS)).count()
    if active + n > plan.max_active_jobs:
        raise PlanLimit(f"The {plan.name} plan runs {plan.max_active_jobs} job(s) at a time and "
                        f"{active} are already queued or running. Wait for them to finish or upgrade for more.")
    return plan.priority


def enqueue(db, kind: str, payload: dict, max_attempts: int = 3) -> Job:
    priority = 0 if kind in SYSTEM_KINDS else check_capacity(db)
    j = Job(kind=kind, payload=payload, max_attempts=max_attempts, priority=priority)
    db.add(j)
    db.commit()
    return j


def _run_job(db, job: Job) -> dict | None:
    from .services import analytics, ideas, publishing, render, strategy

    p = job.payload or {}

    def progress(msg: str):
        job.progress = msg[:200]
        db.commit()

    if job.kind == "research_cycle":
        c = ideas.run_cycle(db, confirmed=p.get("confirmed", False), n=p.get("n"))
        return {"cycle_id": c.id, "ideas": c.idea_count}
    if job.kind == "render_video":
        v = db.get(Video, p["video_id"])
        render.render_video(db, v, animate=p.get("animate", "none"), video_mode=p.get("video_mode"),
                            music_asset_id=p.get("music_asset_id"),
                            voice_style=p.get("voice_style", "calm_narrator_m"), confirmed=p.get("confirmed", True),
                            progress=progress)
        db.add(Notification(title="Video rendered — ready for review", body=f"Video #{v.id} ({v.variant}, {v.edit_style})",
                            level="action", link=f"/editor?video={v.id}"))
        db.commit()
        return {"video_id": v.id, "status": v.status}
    from .modules import job_handler

    if handler := job_handler(job.kind):  # product modules (AI Video Clipper, ...)
        return handler(db, job.kind, p, progress)
    if job.kind == "publish":
        pub = publishing.execute(db, db.get(Publication, p["publication_id"]))
        return {"status": pub.status}
    if job.kind == "sync_analytics":
        return analytics.sync(db)
    if job.kind == "strategy_refresh":
        return strategy.refresh(db, use_ai=p.get("use_ai", False), confirmed=p.get("confirmed", False))
    raise ValueError(f"Unknown job kind {job.kind}")


def process_jobs(db) -> int:
    if not _job_lock.acquire(blocking=False):
        return 0
    try:
        return _process(db)
    finally:
        _job_lock.release()


def _process(db) -> int:
    """Highest plan priority first, then oldest. Each job runs in a session scoped to its workspace."""
    n = 0
    while True:
        with tenancy.unscoped(db):
            nxt = db.query(Job.id, Job.workspace_id).filter(Job.status == "queued", Job.run_after <= utcnow()) \
                .order_by(Job.priority.desc(), Job.id).first()
        if not nxt:
            return n
        jdb = SessionLocal()
        try:
            tenancy.scope(jdb, nxt.workspace_id)
            _run_one(jdb, jdb.get(Job, nxt.id))
        finally:
            jdb.close()
        n += 1


def _run_one(db, job: Job) -> None:
    job.status = "running"
    job.attempts += 1
    db.commit()
    try:
        job.result = _run_job(db, job)
        job.status = "done"
        job.progress = "done"
    except Exception as e:  # noqa: BLE001 - we record and retry
        db.rollback()
        job = db.get(Job, job.id)
        job.last_error = f"{type(e).__name__}: {e}"[:2000]
        from .services.costs import BudgetExceeded, ConfirmationRequired, PlanLimit
        from .services.credits import InsufficientCredits

        permanent = isinstance(e, (BudgetExceeded, ConfirmationRequired, PlanLimit, InsufficientCredits, ValueError))
        if job.attempts < job.max_attempts and not permanent:
            job.status = "queued"
            job.run_after = utcnow() + timedelta(seconds=30 * 2 ** job.attempts)
        else:
            job.status = "failed"
            db.add(Notification(title=f"Job failed: {job.kind}", body=job.last_error[:500], level="error"))
            _refund_failed(db, job)
        log.warning("job %s failed: %s\n%s", job.id, e, traceback.format_exc())
    db.commit()


def _refund_failed(db, job: Job) -> None:
    """Render credits are refunded when a video render finally fails (clip jobs refund themselves)."""
    p = job.payload or {}
    if job.kind == "render_video" and p.get("credits"):
        from .services import credits

        credits.refund(db, float(p["credits"]), f"Refund: video #{p.get('video_id')} render failed", "video",
                       int(p["video_id"]))


def scheduler_tick(db) -> None:
    """Run the per-workspace scheduler for every active workspace (or the single-user studio)."""
    with tenancy.unscoped(db):
        ids = [w.id for w in db.query(Workspace).filter_by(is_active=True).all()] or [None]
    for ws in ids:
        sdb = SessionLocal()
        try:
            tenancy.scope(sdb, ws)
            _tick_workspace(sdb, ws)
        except Exception:  # noqa: BLE001 - one workspace must not stop the others
            log.exception("scheduler tick failed for workspace %s", ws)
        finally:
            sdb.close()


def _tick_workspace(db, ws) -> None:
    from .services import publishing
    from .services.app_settings import get_setting

    for p in publishing.due(db):  # approved + due
        active = db.query(Job).filter(Job.kind == "publish", Job.status.in_(["queued", "running"])).all()
        if not any((j.payload or {}).get("publication_id") == p.id for j in active):
            enqueue(db, "publish", {"publication_id": p.id}, max_attempts=1)  # retries handled in publishing
    for p in db.query(Publication).filter_by(status="processing").all():
        publishing.poll(db, p)
    from .modules.series import service as series

    for s in series.due(db):  # next episode of each series, a few hours before its post time
        planned = series.next_post_time(s, s.next_run_at)
        try:
            series.start_episode(db, s, planned_for=planned)
        except Exception as e:  # noqa: BLE001 - e.g. AI writing off, or the plan's job limit; try the next slot
            s.last_error = str(e)[:400]
        series.plan_next(s, (planned or utcnow()))  # never re-queue the same slot
        db.commit()
    now = time.time()
    if now - _last.get(f"analytics:{ws}", 0) > 6 * 3600:
        _last[f"analytics:{ws}"] = now
        from .services import tiktok

        if tiktok.get_account(db):
            enqueue(db, "sync_analytics", {})
    if now - _last.get(f"approval_nag:{ws}", 0) > 12 * 3600:
        _last[f"approval_nag:{ws}"] = now
        waiting = db.query(Publication).filter_by(status="awaiting_approval").count()
        if waiting and get_setting(db, "publishing").get("require_approval", True):
            db.add(Notification(title=f"{waiting} video(s) awaiting your approval", level="action", link="/calendar"))
            db.commit()


def _loop() -> None:
    interval = get_settings().worker_interval_seconds
    while not _stop.is_set():
        db = SessionLocal()
        try:
            scheduler_tick(db)
            process_jobs(db)
        except Exception:  # noqa: BLE001
            log.exception("worker loop error")
        finally:
            db.close()
        _stop.wait(interval)


def start() -> None:
    global _thread
    db = SessionLocal()
    try:  # recover jobs interrupted by a restart
        for j in db.query(Job).filter_by(status="running").all():
            j.status = "queued"
        for v in db.query(Video).filter_by(status="rendering").all():  # noqa: SIM113
            v.status = "queued"
        db.commit()
    finally:
        db.close()
    _stop.clear()
    _thread = threading.Thread(target=_loop, name="mindalgi-worker", daemon=True)
    _thread.start()


def stop() -> None:
    _stop.set()


def kick() -> None:
    """Process the queue right away in a short-lived thread (so UI actions feel immediate)."""
    if not get_settings().worker_enabled:
        return  # tests / manual mode: caller runs process_jobs() itself
    def run():
        db = SessionLocal()
        try:
            process_jobs(db)
        finally:
            db.close()
    threading.Thread(target=run, daemon=True).start()


def is_running() -> bool:
    return bool(_thread and _thread.is_alive())
