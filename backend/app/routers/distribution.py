"""TikTok account, publishing calendar, analytics, strategy, comments."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import worker
from ..config import get_settings
from ..db import get_db
from ..models import Comment, Publication, Script, StrategyLesson, Video, utcnow
from ..security import audit
from ..services import analytics, comments as comments_svc, publishing, strategy, tiktok
from ..services.app_settings import get_setting
from .common import media_url, to_dict

router = APIRouter(prefix="/api")


# ---------------------------------------------------------------- TikTok
@router.get("/tiktok/status")
def tt_status(db: Session = Depends(get_db)):
    acc = tiktok.get_account(db)
    return {"configured": tiktok.configured(db), "redirect_uri": tiktok.redirect_uri(), "scopes_requested": tiktok.SCOPES,
            "account": to_dict(acc, exclude={"access_token_enc", "refresh_token_enc"}) if acc else None,
            "review_pending": not get_setting(db, "tiktok_platform").get("app_reviewed")}


@router.get("/tiktok/capabilities")
def tt_capabilities(db: Session = Depends(get_db)):
    return tiktok.capabilities(db)


@router.post("/tiktok/connect")
def tt_connect(db: Session = Depends(get_db)):
    return {"authorize_url": tiktok.authorize_url(db)}


@router.get("/tiktok/callback")
def tt_callback(code: str | None = None, state: str | None = None, error: str | None = None,
                error_description: str | None = None, db: Session = Depends(get_db)):
    front = get_settings().frontend_origin.rstrip("/")
    if error or not code or not state:
        return RedirectResponse(f"{front}/tiktok?error={error or 'missing_code'}")
    try:
        tiktok.handle_callback(db, code, state)
    except tiktok.TikTokError as e:
        return RedirectResponse(f"{front}/tiktok?error={e.code or 'oauth_failed'}")
    return RedirectResponse(f"{front}/tiktok?connected=1")


@router.post("/tiktok/disconnect")
def tt_disconnect(db: Session = Depends(get_db)):
    return {"disconnected": tiktok.disconnect(db)}


@router.post("/tiktok/refresh")
def tt_refresh(db: Session = Depends(get_db)):
    acc = tiktok.get_account(db)
    if not acc:
        raise HTTPException(400, "Not connected")
    return to_dict(tiktok.refresh_profile(db, acc), exclude={"access_token_enc", "refresh_token_enc"})


@router.get("/tiktok/videos")
def tt_videos(db: Session = Depends(get_db)):
    return tiktok.list_videos(db)


@router.get("/tiktok/creator-info")
def tt_creator(db: Session = Depends(get_db)):
    acc = tiktok.get_account(db)
    if not acc:
        raise HTTPException(400, "Not connected")
    return tiktok.creator_info(db, acc)


# ---------------------------------------------------------------- publications / calendar
def _title(db: Session, p: Publication, v: Video | None) -> str:
    """Script title, else the AI Video Clipper clip's title, else the caption's opening words."""
    s = db.get(Script, v.script_id) if v and v.script_id else None
    if s and s.title:
        return s.title
    if v and v.clip_id:
        try:  # the clipper is an optional module
            from ..modules.clipping.models import Clip
            c = db.get(Clip, v.clip_id)
            if c and c.title:
                return c.title
        except ImportError:
            pass
    words = (p.caption or "").split()
    return " ".join(words[:8]) + ("…" if len(words) > 8 else "")


def _pub(db: Session, p: Publication) -> dict:
    v = db.get(Video, p.video_id)
    return {**to_dict(p), "video_url": media_url(v.path) if v else None,
            "thumbnail_url": media_url(v.thumbnail_path) if v else None, "title": _title(db, p, v),
            "uses_placeholder_media": v.uses_placeholder_media if v else None}


@router.get("/publications")
def list_pubs(db: Session = Depends(get_db), status: str | None = None):
    q = db.query(Publication)
    if status:
        q = q.filter(Publication.status.in_(status.split(",")))
    return [_pub(db, p) for p in q.order_by(Publication.scheduled_at.is_(None), Publication.scheduled_at.desc()).limit(300).all()]


class PubIn(BaseModel):
    video_id: int
    caption: str = Field(max_length=2200)
    hashtags: list[str] = []
    scheduled_at: datetime | None = None
    mode: str | None = Field(default=None, pattern="^(direct|draft|manual)$")
    privacy_level: str | None = Field(default=None, pattern="^(PUBLIC_TO_EVERYONE|MUTUAL_FOLLOW_FRIENDS|FOLLOWER_OF_CREATOR|SELF_ONLY)$")
    ai_disclosure: bool | None = None
    # TikTok's Direct Post rules: interactions start switched off and the creator turns them on.
    allow_comment: bool = False
    allow_duet: bool = False
    allow_stitch: bool = False
    commercial: bool = False
    brand_organic: bool = False   # promotes the creator's own brand -> "Promotional content"
    brand_content: bool = False   # promotes a third party -> "Paid partnership"


def check_direct_post(mode: str | None, privacy: str | None, commercial: bool, organic: bool, branded: bool) -> None:
    """TikTok's Direct Post UX rules, enforced on the server too."""
    if mode != "direct":
        return
    if not privacy:
        raise HTTPException(400, "Choose who can see this post. TikTok requires you to pick it; there's no default.")
    if commercial and not (organic or branded):
        raise HTTPException(400, "You need to indicate if your content promotes yourself, a third party, or both.")
    if branded and privacy == "SELF_ONLY":
        raise HTTPException(400, "Branded content visibility cannot be set to private.")


@router.post("/publications")
def create_pub(body: PubIn, db: Session = Depends(get_db)):
    v = db.get(Video, body.video_id)
    if not v:
        raise HTTPException(404, "Video not found")
    sched = _utc_naive(body.scheduled_at)
    check_direct_post(body.mode, body.privacy_level, body.commercial, body.brand_organic, body.brand_content)
    from .. import tenancy
    from ..services import permissions

    permissions.require_quota(db, tenancy.current(db), "publishes_per_day", 1)
    p = publishing.create(db, v, caption=body.caption, hashtags=body.hashtags, scheduled_at=sched, mode=body.mode,
                          privacy_level=body.privacy_level, ai_disclosure=body.ai_disclosure,
                          interactions={"disable_comment": not body.allow_comment, "disable_duet": not body.allow_duet,
                                        "disable_stitch": not body.allow_stitch},
                          brand_organic=body.commercial and body.brand_organic,
                          brand_content=body.commercial and body.brand_content)
    return _pub(db, p)


class PubPatch(BaseModel):
    caption: str | None = None
    hashtags: list[str] | None = None
    scheduled_at: datetime | None = None
    mode: str | None = Field(default=None, pattern="^(direct|draft|manual)$")
    privacy_level: str | None = Field(default=None, pattern="^(PUBLIC_TO_EVERYONE|MUTUAL_FOLLOW_FRIENDS|FOLLOWER_OF_CREATOR|SELF_ONLY)$")
    ai_disclosure: bool | None = None
    disable_comment: bool | None = None
    disable_duet: bool | None = None
    disable_stitch: bool | None = None
    brand_organic: bool | None = None
    brand_content: bool | None = None


@router.patch("/publications/{pid}")
def patch_pub(pid: int, body: PubPatch, db: Session = Depends(get_db)):
    p = db.get(Publication, pid) or _404()
    if p.status not in ("awaiting_approval", "scheduled", "manual_pending"):
        raise HTTPException(400, f"Cannot edit a publication that is {p.status}")
    data = body.model_dump(exclude_none=True)
    if "scheduled_at" in data:
        data["scheduled_at"] = _utc_naive(data["scheduled_at"])
    if (data.get("brand_content", p.brand_content) and data.get("privacy_level", p.privacy_level) == "SELF_ONLY"
            and data.get("mode", p.mode) == "direct"):
        raise HTTPException(400, "Branded content visibility cannot be set to private.")
    for k, v in data.items():
        setattr(p, k, v)
    if p.status == "scheduled" and set(data) - {"scheduled_at"}:
        p.status, p.approved = "awaiting_approval", False  # material change -> re-approve
    audit(db, "publication.update", "publication", p.id, {"fields": list(data)})
    db.commit()
    return _pub(db, p)


@router.post("/publications/{pid}/approve")
def approve_pub(pid: int, db: Session = Depends(get_db)):
    p = publishing.approve(db, db.get(Publication, pid) or _404())
    worker.kick()
    return _pub(db, p)


@router.post("/publications/{pid}/cancel")
def cancel_pub(pid: int, db: Session = Depends(get_db)):
    return _pub(db, publishing.cancel(db, db.get(Publication, pid) or _404()))


@router.post("/publications/{pid}/retry")
def retry_pub(pid: int, db: Session = Depends(get_db)):
    p = db.get(Publication, pid) or _404()
    if p.status != "failed" or not p.approved:
        raise HTTPException(400, "Only approved, failed publications can be retried")
    p.status, p.attempts, p.next_retry_at = "scheduled", 0, None
    db.commit()
    return _pub(db, p)


class ManualIn(BaseModel):
    share_url: str | None = None
    tiktok_video_id: str | None = None


@router.post("/publications/{pid}/post-now")
def post_now(pid: int, db: Session = Depends(get_db)):
    """Send an approved, scheduled post now instead of waiting for its time. Never skips approval."""
    p = db.get(Publication, pid) or _404()
    if p.status != "scheduled" or not p.approved:
        raise HTTPException(400, "Only approved, scheduled posts can be sent now")
    p.scheduled_at, p.next_retry_at = utcnow(), None
    audit(db, "publication.post_now", "publication", p.id)
    db.commit()
    worker.kick()
    return _pub(db, p)


@router.post("/publications/{pid}/manual-published")
def manual_pub(pid: int, body: ManualIn, db: Session = Depends(get_db)):
    p = db.get(Publication, pid) or _404()
    if not p.approved and p.status == "awaiting_approval":
        raise HTTPException(400, "Approve it first")
    return _pub(db, publishing.mark_manual_published(db, p, share_url=body.share_url, tiktok_video_id=body.tiktok_video_id))


@router.post("/publications/{pid}/poll")
def poll_pub(pid: int, db: Session = Depends(get_db)):
    return _pub(db, publishing.poll(db, db.get(Publication, pid) or _404()))


@router.get("/calendar")
def calendar(db: Session = Depends(get_db)):
    return {"plan": analytics.weekly_plan(db), "best_times": analytics.best_posting_times(db),
            "publishing": get_setting(db, "publishing"), "publications": list_pubs(db)}


# ---------------------------------------------------------------- analytics
@router.get("/analytics/summary")
def an_summary(db: Session = Depends(get_db)):
    s = analytics.summary(db)
    for r in s["videos"]:
        r["thumbnail_url"] = media_url(r.pop("thumbnail", None))
    return s


@router.post("/analytics/sync")
def an_sync(db: Session = Depends(get_db)):
    return analytics.sync(db)


class ManualMetricIn(BaseModel):
    views: int | None = Field(default=None, ge=0)
    likes: int | None = Field(default=None, ge=0)
    comments: int | None = Field(default=None, ge=0)
    shares: int | None = Field(default=None, ge=0)
    saves: int | None = Field(default=None, ge=0)
    avg_watch_time_s: float | None = Field(default=None, ge=0)
    completion_rate: float | None = Field(default=None, ge=0, le=1)
    followers_gained: int | None = None
    retention_curve: list[float] | None = None


@router.post("/analytics/manual/{pid}")
def an_manual(pid: int, body: ManualMetricIn, db: Session = Depends(get_db)):
    db.get(Publication, pid) or _404()
    return to_dict(analytics.add_manual(db, pid, body.model_dump()))


# ---------------------------------------------------------------- strategy
@router.get("/strategy")
def get_strategy(db: Session = Depends(get_db)):
    brand = get_setting(db, "brand")
    lessons = db.query(StrategyLesson).order_by(StrategyLesson.active.desc(), StrategyLesson.created_at.desc()).all()
    return {"brand": brand, "lessons": [to_dict(l) for l in lessons]}


class StratIn(BaseModel):
    use_ai: bool = False
    confirmed: bool = False


@router.post("/strategy/refresh")
def refresh_strategy(body: StratIn, db: Session = Depends(get_db)):
    return strategy.refresh(db, use_ai=body.use_ai, confirmed=body.confirmed)


class LessonIn(BaseModel):
    category: str = "audience"
    insight: str = Field(min_length=5)


@router.post("/strategy/lessons")
def add_lesson(body: LessonIn, db: Session = Depends(get_db)):
    l = StrategyLesson(category=body.category, insight=body.insight, source="manual", confidence="medium")
    db.add(l)
    db.commit()
    return to_dict(l)


@router.patch("/strategy/lessons/{lid}")
def toggle_lesson(lid: int, body: dict, db: Session = Depends(get_db)):
    l = db.get(StrategyLesson, lid) or _404()
    l.active = bool(body.get("active", l.active))
    db.commit()
    return to_dict(l)


# ---------------------------------------------------------------- comments
@router.get("/comments")
def list_comments(db: Session = Depends(get_db), category: str | None = None):
    q = db.query(Comment)
    if category:
        q = q.filter_by(category=category)
    rows = q.order_by(Comment.id.desc()).limit(500).all()
    cats: dict[str, int] = {}
    for c in db.query(Comment).all():
        cats[c.category] = cats.get(c.category, 0) + 1
    return {"items": [to_dict(c) for c in rows], "counts": cats}


class ImportIn(BaseModel):
    text: str = Field(min_length=1, max_length=100_000)
    publication_id: int | None = None


@router.post("/comments/import")
def import_comments(body: ImportIn, db: Session = Depends(get_db)):
    cs = comments_svc.import_comments(db, body.text, body.publication_id)
    return {"imported": len(cs)}


class AnalyseIn(BaseModel):
    confirmed: bool = False


@router.post("/comments/analyse")
def analyse_comments(body: AnalyseIn, db: Session = Depends(get_db)):
    cs = db.query(Comment).filter(Comment.reply_status == "none").limit(60).all()
    return comments_svc.analyse(db, cs, confirmed=body.confirmed)


@router.patch("/comments/{cid}")
def patch_comment(cid: int, body: dict, db: Session = Depends(get_db)):
    c = db.get(Comment, cid) or _404()
    for k in ("category", "suggested_reply", "reply_status", "is_spam"):
        if k in body:
            setattr(c, k, body[k])
    db.commit()
    return to_dict(c)


def _utc_naive(dt: datetime | None) -> datetime | None:
    """All times are stored as naive UTC."""
    if dt is None or dt.tzinfo is None:
        return dt
    return dt.astimezone(timezone.utc).replace(tzinfo=None)


def _404():
    raise HTTPException(404, "Not found")
