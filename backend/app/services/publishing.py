"""Approval-first publishing workflow, scheduling, duplicate prevention, safe retries, manual fallback."""
from __future__ import annotations

import hashlib
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from ..models import Idea, Notification, Publication, Video, utcnow
from ..security import audit
from . import media, tiktok
from .app_settings import get_setting

MAX_ATTEMPTS = 4


class PublishError(Exception):
    pass


def file_fingerprint(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def notify(db: Session, title: str, body: str = "", level: str = "info", link: str | None = None) -> None:
    db.add(Notification(title=title, body=body, level=level, link=link))


def create(db: Session, video: Video, *, caption: str, hashtags: list[str], scheduled_at: datetime | None,
           mode: str | None = None, privacy_level: str | None = None, ai_disclosure: bool | None = None,
           interactions: dict | None = None, brand_organic: bool = False, brand_content: bool = False) -> Publication:
    if video.status not in ("rendered", "approved"):
        raise PublishError("Only rendered videos can be queued for publishing")
    if not (video.validation or {}).get("ok"):
        raise PublishError("Video failed quality validation; re-render before publishing")
    pub_cfg = get_setting(db, "publishing")
    fp = file_fingerprint(str(media.abs_path(video.path)))
    dup = db.query(Publication).filter(Publication.content_fingerprint == fp,
                                       Publication.status.notin_(["cancelled", "failed"])).first()
    if dup:
        raise PublishError(f"Duplicate: this exact video is already in publication #{dup.id} ({dup.status})")
    same_idea = video.idea_id is not None and db.query(Publication).join(Video, Video.id == Publication.video_id).filter(
        Video.idea_id == video.idea_id, Publication.status.in_(["published", "scheduled", "publishing", "processing"])).first()
    if same_idea:
        raise PublishError(f"Another video for the same idea is already {same_idea.status} (publication #{same_idea.id}). Cancel it or pick a different idea.")
    p = Publication(video_id=video.id, caption=caption, hashtags=hashtags, scheduled_at=scheduled_at,
                    mode=mode or pub_cfg["default_mode"], privacy_level=privacy_level or pub_cfg["default_privacy"],
                    ai_disclosure=pub_cfg["ai_disclosure_default"] if ai_disclosure is None else ai_disclosure,
                    status="awaiting_approval", content_fingerprint=fp,
                    brand_organic=brand_organic, brand_content=brand_content,
                    **(interactions or {"disable_comment": True, "disable_duet": True, "disable_stitch": True}))
    if p.mode == "manual":
        p.status = "awaiting_approval"
    db.add(p)
    db.flush()
    from .. import tenancy
    from . import permissions

    auto_ok = permissions.has_feature(db, tenancy.current(db), "auto_publish")  # lost on downgrade/expiry
    if auto_ok and pub_cfg.get("auto_publish_enabled") and not pub_cfg.get("require_approval", True) \
            and pub_cfg.get("auto_publish_acknowledged_at"):
        _approve(db, p, actor="auto_publish")
    else:
        notify(db, "Video needs your approval", f"“{caption[:80]}” is waiting for approval.", "action", f"/calendar?pub={p.id}")
    audit(db, "publication.create", "publication", p.id, {"mode": p.mode, "scheduled_at": str(scheduled_at)})
    db.commit()
    return p


def _approve(db: Session, p: Publication, actor: str = "user") -> None:
    p.approved = True
    p.approved_at = utcnow()
    if p.mode == "manual":
        p.status = "manual_pending"
    else:
        p.status = "scheduled"
        p.scheduled_at = p.scheduled_at or utcnow()
    video = db.get(Video, p.video_id)
    if video and video.status == "rendered":
        video.status = "approved"
        video.approved_at = utcnow()
    idea = db.get(Idea, video.idea_id) if video and video.idea_id else None
    if idea:
        idea.status = "ready_to_publish"
    audit(db, "publication.approve", "publication", p.id, actor=actor)


def approve(db: Session, p: Publication) -> Publication:
    if p.status != "awaiting_approval":
        raise PublishError(f"Publication is {p.status}, not awaiting approval")
    acc = tiktok.get_account(db)
    if p.mode != "manual" and not acc:
        raise PublishError("Connect your TikTok account first, or switch this publication to manual mode")
    granted = tiktok.granted_scopes(acc)
    need = {"direct": "video.publish", "draft": "video.upload"}.get(p.mode)
    if need and granted and need not in granted:
        raise PublishError(f"TikTok hasn't granted {need} to your app, so {p.mode} mode can't work. "
                           f"Switch this publication to {'draft' if 'video.upload' in granted else 'manual'} mode.")
    _approve(db, p)
    db.commit()
    return p


def cancel(db: Session, p: Publication) -> Publication:
    if p.status in ("published", "publishing", "processing"):
        raise PublishError("Already sent to TikTok; delete it from TikTok directly if needed")
    p.status = "cancelled"
    audit(db, "publication.cancel", "publication", p.id)
    db.commit()
    return p


def mark_manual_published(db: Session, p: Publication, *, share_url: str | None, tiktok_video_id: str | None) -> Publication:
    p.status = "published"
    p.published_at = utcnow()
    p.share_url = share_url
    p.tiktok_video_id = tiktok_video_id or _id_from_url(share_url)
    _mark_idea(db, p, "published")
    audit(db, "publication.manual_published", "publication", p.id, {"url": share_url})
    db.commit()
    return p


def _id_from_url(url: str | None) -> str | None:
    if url and "/video/" in url:
        return url.split("/video/")[1].split("?")[0].strip("/") or None
    return None


def _mark_idea(db: Session, p: Publication, status: str) -> None:
    v = db.get(Video, p.video_id)
    idea = db.get(Idea, v.idea_id) if v and v.idea_id else None
    if idea:
        idea.status = status


def _today_count(db: Session) -> int:
    start = utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    return db.query(Publication).filter(Publication.published_at >= start,
                                        Publication.status.in_(["published", "processing", "sent_to_drafts"])).count()


def execute(db: Session, p: Publication) -> Publication:
    """Upload one approved publication. Recoverable failures are retried with exponential backoff."""
    if not p.approved:
        raise PublishError("Refusing to publish without approval")
    if p.status not in ("scheduled",):
        return p
    cfg = get_setting(db, "publishing")
    if _today_count(db) >= int(cfg.get("max_videos_per_day", 2)):
        p.next_retry_at = (utcnow() + timedelta(days=1)).replace(hour=int(cfg["fallback_posting_hours"][0]), minute=0)
        p.last_error = "Daily posting cap reached; moved to tomorrow"
        db.commit()
        return p
    video = db.get(Video, p.video_id)
    p.status = "publishing"
    p.attempts += 1
    db.commit()
    caption = (p.caption + " " + " ".join(h if h.startswith("#") else f"#{h}" for h in (p.hashtags or []))).strip()
    try:
        publish_id = tiktok.upload_video(db, path=str(media.abs_path(video.path)), caption=caption, mode=p.mode,
                                         privacy_level=p.privacy_level, disable_comment=p.disable_comment,
                                         disable_duet=p.disable_duet, disable_stitch=p.disable_stitch,
                                         brand_organic=p.brand_organic, brand_content=p.brand_content,
                                         duration_s=video.duration_s, is_aigc=p.ai_disclosure)
        p.tiktok_publish_id = publish_id
        p.status = "processing"
        p.last_error = None
    except tiktok.TikTokError as e:
        p.last_error = str(e)
        if e.retryable and p.attempts < MAX_ATTEMPTS:
            p.status = "scheduled"
            p.next_retry_at = utcnow() + timedelta(minutes=5 * 2 ** p.attempts)
        else:
            p.status = "failed"
            notify(db, "Publishing failed", f"Publication #{p.id}: {e}", "error", f"/calendar?pub={p.id}")
    audit(db, "publication.execute", "publication", p.id, {"status": p.status, "error": p.last_error}, actor="system")
    db.commit()
    return p


def poll(db: Session, p: Publication) -> Publication:
    if p.status != "processing" or not p.tiktok_publish_id:
        return p
    try:
        s = tiktok.publish_status(db, p.tiktok_publish_id)
    except tiktok.TikTokError as e:
        p.last_error = str(e)
        db.commit()
        return p
    st = s.get("status")
    if st == "PUBLISH_COMPLETE":
        p.status = "published"
        p.published_at = utcnow()
        ids = s.get("publicaly_available_post_id") or s.get("publicly_available_post_id") or []
        if ids:
            p.tiktok_video_id = str(ids[0])
        _mark_idea(db, p, "published")
        notify(db, "Published to TikTok", f"Publication #{p.id} is live ({p.privacy_level}).", "info", f"/calendar?pub={p.id}")
    elif st == "SEND_TO_USER_INBOX":
        p.status = "sent_to_drafts"
        p.published_at = utcnow()
        notify(db, "Sent to your TikTok inbox", "Open TikTok → Inbox → finish posting. Then link the live video in the calendar.", "action", f"/calendar?pub={p.id}")
    elif st == "FAILED":
        p.status = "failed"
        p.last_error = s.get("fail_reason", "TikTok reported FAILED")
        notify(db, "TikTok rejected the upload", p.last_error, "error", f"/calendar?pub={p.id}")
    db.commit()
    return p


def due(db: Session) -> list[Publication]:
    now = utcnow()
    q = db.query(Publication).filter(Publication.status == "scheduled", Publication.approved.is_(True),
                                     Publication.scheduled_at <= now)
    return [p for p in q.all() if not p.next_retry_at or p.next_retry_at <= now]
