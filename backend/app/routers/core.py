"""Overview, settings, credentials vault, costs, notifications, jobs, audit log."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import (AuditLog, Idea, Job, Notification, Publication, ResearchCycle, StrategyLesson, TrendSignal,
                      UsageRecord, Video)
from ..security import KNOWN_CREDENTIALS, delete_secret, secret_status, set_secret
from ..services import analytics, costs, llm, media, tiktok
from ..services.app_settings import DEFAULTS, PLATFORM_KEYS, all_settings, get_setting, update_setting
from ..services.render import EDIT_STYLES
from ..providers.voice import VOICE_STYLES
from .common import media_url, to_dict

router = APIRouter(prefix="/api")


@router.get("/health")
def health(db: Session = Depends(get_db)):
    return {"ok": True, "ffmpeg": media.ffmpeg_exe(), "ai": llm.available(db), "ai_key_saved": llm.configured(db), "tiktok_configured": tiktok.configured(db),
            "tiktok_connected": tiktok.get_account(db) is not None}


@router.get("/overview")
def overview(db: Session = Depends(get_db)):
    summ = analytics.summary(db)
    acc = tiktok.get_account(db)
    upcoming = db.query(Publication).filter(Publication.status.in_(["scheduled", "awaiting_approval", "manual_pending"])) \
        .order_by(Publication.scheduled_at.is_(None), Publication.scheduled_at).limit(6).all()
    ideas = db.query(Idea).filter(Idea.status.in_(["discovered", "researching", "approved"])) \
        .order_by(Idea.opportunity_score.desc()).limit(6).all()
    signals = db.query(TrendSignal).order_by(TrendSignal.fetched_at.desc(), TrendSignal.metric_value.desc()).limit(8).all()
    lessons = db.query(StrategyLesson).filter_by(active=True).order_by(StrategyLesson.created_at.desc()).limit(5).all()
    last_cycle = db.query(ResearchCycle).order_by(ResearchCycle.id.desc()).first()
    pipeline = {s: db.query(Idea).filter_by(status=s).count() for s in
                ("discovered", "approved", "in_production", "ready_to_publish", "published", "performing", "rejected")}
    brand = get_setting(db, "brand")
    return {
        "published_videos": summ["published_count"], "total_views": summ["total_views"] if summ["with_metrics"] else None,
        "followers_gained": summ["followers_gained"], "follower_count": acc.follower_count if acc else None,
        "best_video": summ["best_video"], "baseline_median_views": summ["baseline_median_views"],
        "awaiting_approval": db.query(Publication).filter_by(status="awaiting_approval").count(),
        "videos_to_review": db.query(Video).filter_by(status="rendered").count(),
        "videos_made": db.query(Video).count(),  # 0 = brand-new workspace: the Overview shows "Start here"
        "upcoming": [{**to_dict(p), "thumbnail": media_url(db.get(Video, p.video_id).thumbnail_path)} for p in upcoming],
        "top_ideas": [to_dict(i) for i in ideas], "signals": [to_dict(s) for s in signals],
        "lessons": [to_dict(l) for l in lessons], "pipeline": pipeline,
        "strategy": {"positioning": brand["positioning"], "pillars": brand["pillars"],
                     "current": brand.get("current_strategy")},
        "last_cycle": to_dict(last_cycle) if last_cycle else None, "costs": costs.spend_summary(db),
        "views_timeline": summ["views_timeline"], "tiktok_connected": acc is not None, "ai_configured": llm.available(db), "ai_key_saved": llm.configured(db),
    }


# ---------------------------------------------------------------- settings
@router.get("/settings")
def get_settings_all(request: Request, db: Session = Depends(get_db)):
    vals = all_settings(db)
    if not _is_admin(request):  # platform settings (credit pricing, platform budget, models) are admin-only
        vals = {k: v for k, v in vals.items() if k not in PLATFORM_KEYS}
    return {"settings": vals, "edit_styles": {k: v["label"] for k, v in EDIT_STYLES.items()},
            "voice_styles": {k: v[0] for k, v in VOICE_STYLES.items()}, "providers": media.provider_matrix(db),
            "tiktok_redirect_uri": tiktok.redirect_uri(), "llm_prices": costs.LLM_PRICES, "media_prices": costs.MEDIA_PRICES}


class SettingPatch(BaseModel):
    value: dict | list | str | int | float | bool | None


def _can(request: Request, permission: str) -> bool:
    from ..services import permissions

    ctx = getattr(request.state, "ctx", None)
    return bool(ctx) and permissions.role_can(ctx.user, permission)


def _is_admin(request: Request) -> bool:
    return _can(request, "platform.settings")


@router.put("/settings/{key}")
def put_setting(key: str, body: SettingPatch, request: Request, db: Session = Depends(get_db)):
    if key not in DEFAULTS:
        raise HTTPException(404, "Unknown setting")
    if key in PLATFORM_KEYS and not _is_admin(request):
        raise HTTPException(403, "This is a platform setting; only admins can change it")
    v = body.value
    if key == "publishing" and isinstance(v, dict):
        if v.get("auto_publish_enabled"):
            from ..services import permissions

            ctx = getattr(request.state, "ctx", None)
            if ctx is not None and not permissions.has_feature(db, ctx.ws, "auto_publish"):
                raise HTTPException(403, {"plan_limit": True, "message": "Automatic publishing isn't included in "
                                          "your plan. Posts still publish after you approve them."})
            if not v.get("acknowledge_auto_publish"):
                raise HTTPException(400, "Enabling automatic publishing requires explicit acknowledgement")
            from ..models import utcnow
            v["auto_publish_acknowledged_at"] = utcnow().isoformat()
        v.pop("acknowledge_auto_publish", None)
        if "max_videos_per_day" in v and not (1 <= int(v["max_videos_per_day"]) <= 6):
            raise HTTPException(400, "max_videos_per_day must be between 1 and 6")
    if key == "budget" and isinstance(v, dict):
        for k2 in ("monthly_limit_usd", "daily_limit_usd", "per_video_limit_usd", "require_confirmation_above_usd"):
            if k2 in v and (not isinstance(v[k2], (int, float)) or v[k2] < 0):
                raise HTTPException(400, f"{k2} must be a non-negative number")
    if key == "clipping" and isinstance(v, dict):
        for k2, x in v.items():
            if k2 not in ("plan", "whisper_model") and (not isinstance(x, (int, float)) or x < 0):
                raise HTTPException(400, f"{k2} must be a non-negative number")
        if key == "clipping":
            cur = {**get_setting(db, "clipping"), **v}
            if not (5 <= cur["min_len"] < cur["max_len"] <= 180):
                raise HTTPException(400, "Clip length range must satisfy 5 <= shortest < longest <= 180 seconds")
            if not (1 <= cur["max_clips"] <= 20) or not (0 <= cur["min_score"] <= 95):
                raise HTTPException(400, "Max clips must be 1-20 and the quality bar 0-95")
    return {"key": key, "value": update_setting(db, key, v)}


# ---------------------------------------------------------------- credentials (write-only vault)
def _admin_only(request: Request) -> None:
    if not _can(request, "platform.integrations"):
        raise HTTPException(403, "Provider keys are managed by the platform admin")


@router.get("/credentials")
def list_credentials(request: Request, db: Session = Depends(get_db)):
    _admin_only(request)
    return secret_status(db)


class SecretIn(BaseModel):
    value: str = Field(min_length=4, max_length=4000)


@router.put("/credentials/{name}")
def put_credential(name: str, body: SecretIn, request: Request, db: Session = Depends(get_db)):
    _admin_only(request)
    if name not in KNOWN_CREDENTIALS:
        raise HTTPException(404, "Unknown credential name")
    set_secret(db, name, body.value)
    return {"name": name, "configured": True}


@router.delete("/credentials/{name}")
def del_credential(name: str, request: Request, db: Session = Depends(get_db)):
    _admin_only(request)
    return {"deleted": delete_secret(db, name)}


@router.post("/credentials/test/anthropic")
def test_anthropic(request: Request, db: Session = Depends(get_db)):
    """Free check (lists models; no tokens billed). Same check as Admin → Integrations."""
    _admin_only(request)
    from ..services import integrations

    ctx = getattr(request.state, "ctx", None)
    r = integrations.test(db, "anthropic", actor=f"admin:{ctx.user.id}" if ctx else "admin")
    return {"ok": bool(r["ok"]), "message": r["message"], **({} if r["ok"] else {"error": r["message"]})}


# ---------------------------------------------------------------- costs / notifications / jobs / audit
@router.get("/costs")
def get_costs(db: Session = Depends(get_db)):
    recent = db.query(UsageRecord).order_by(UsageRecord.at.desc()).limit(100).all()
    per_video = {}
    for v in db.query(Video).all():
        per_video[v.id] = v.cost_usd
    return {"summary": costs.spend_summary(db), "recent": [to_dict(r) for r in recent], "per_video": per_video,
            "budget": get_setting(db, "budget")}


@router.get("/notifications")
def notifications(db: Session = Depends(get_db)):
    rows = db.query(Notification).order_by(Notification.at.desc()).limit(50).all()
    return {"unread": db.query(Notification).filter_by(read=False).count(), "items": [to_dict(n) for n in rows]}


@router.post("/notifications/read-all")
def read_all(db: Session = Depends(get_db)):
    db.query(Notification).filter_by(read=False).update({"read": True})
    db.commit()
    return {"ok": True}


@router.get("/jobs")
def jobs(db: Session = Depends(get_db), status: str | None = None):
    q = db.query(Job)
    if status:
        q = q.filter_by(status=status)
    return [to_dict(j) for j in q.order_by(Job.id.desc()).limit(50).all()]


@router.get("/jobs/{job_id}")
def job(job_id: int, db: Session = Depends(get_db)):
    j = db.get(Job, job_id)
    if not j:
        raise HTTPException(404)
    return to_dict(j)


@router.get("/audit")
def audit_log(db: Session = Depends(get_db), limit: int = 100):
    return [to_dict(a) for a in db.query(AuditLog).order_by(AuditLog.at.desc()).limit(min(limit, 500)).all()]

