"""Official TikTok integration: Login Kit (OAuth v2), Display API, Content Posting API.

What needs approval (see docs/TIKTOK_SETUP.md):
  - user.info.basic / user.info.profile / user.info.stats, video.list : Login Kit + Display API products
  - video.upload  (send to the creator's TikTok inbox as a draft)       : Content Posting API product
  - video.publish (Direct Post)                                        : Content Posting API + Direct Post
  - Until your app passes TikTok's audit, Direct Post only allows SELF_ONLY (private) visibility.
  - Comments are NOT readable through these APIs; the community module uses manual import.
  - Saves, watch time, completion rate and retention are NOT in the Display API.
Your TikTok password is never requested or seen: authorisation happens on tiktok.com.
"""
from __future__ import annotations

import base64
import hashlib
import secrets
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlencode

import httpx
from sqlalchemy.orm import Session

from ..config import get_settings
from .app_settings import get_setting
from ..models import AccountSnapshot, OAuthState, TikTokAccount, utcnow
from ..security import audit, decrypt, encrypt, get_secret
from . import media, pull_links

AUTH_URL = "https://www.tiktok.com/v2/auth/authorize/"
API = "https://open.tiktokapis.com/v2"
SCOPES = ["user.info.basic", "user.info.profile", "user.info.stats", "video.list", "video.upload", "video.publish"]
USER_FIELDS = "open_id,union_id,avatar_url,display_name,username,follower_count,following_count,likes_count,video_count"
VIDEO_FIELDS = "id,title,create_time,cover_image_url,share_url,view_count,like_count,comment_count,share_count,duration"
MIN_CHUNK, MAX_CHUNK = 5 * 1024 * 1024, 64 * 1024 * 1024
# Init errors meaning TikTok won't pull from our URL (prefix not verified for pull_by_url): fall back to FILE_UPLOAD.
PULL_FALLBACK_CODES = {"url_ownership_unverified"}


class TikTokError(Exception):
    def __init__(self, message: str, code: str | None = None, retryable: bool = False):
        super().__init__(message)
        self.code = code
        self.retryable = retryable


def redirect_uri() -> str:
    return f"{get_settings().public_backend_url.rstrip('/')}/api/tiktok/callback"


def configured(db: Session) -> bool:
    return bool(get_secret(db, "TIKTOK_CLIENT_KEY") and get_secret(db, "TIKTOK_CLIENT_SECRET"))


def _check_account_limit(db: Session, open_id: str) -> None:
    from .. import tenancy

    ws = tenancy.current(db)
    if ws is None:
        return
    from . import billing

    with tenancy.unscoped(db):
        taken = db.query(TikTokAccount).filter(TikTokAccount.open_id == open_id,
                                               TikTokAccount.workspace_id != ws).first()
    if taken:
        raise TikTokError("This TikTok account is already connected to another Mindalgi workspace")
    plan = billing.effective_plan(db, ws)
    if db.query(TikTokAccount).count() >= plan.tiktok_accounts:
        raise TikTokError(f"The {plan.name} plan connects up to {plan.tiktok_accounts} TikTok account(s). "
                          "Disconnect one or upgrade your plan.")


def get_account(db: Session) -> TikTokAccount | None:
    return db.query(TikTokAccount).order_by(TikTokAccount.id.desc()).first()


# ---------------------------------------------------------------- OAuth
def authorize_url(db: Session, scopes: list[str] | None = None) -> str:
    if not configured(db):
        raise TikTokError("Add TIKTOK_CLIENT_KEY and TIKTOK_CLIENT_SECRET in Settings first", "not_configured")
    state = secrets.token_urlsafe(24)
    verifier = secrets.token_urlsafe(48)
    db.add(OAuthState(state=state, code_verifier=verifier))
    db.commit()
    params = {"client_key": get_secret(db, "TIKTOK_CLIENT_KEY"), "response_type": "code",
              "scope": ",".join(scopes or SCOPES), "redirect_uri": redirect_uri(), "state": state}
    if get_settings().environment == "desktop_pkce":  # only for desktop-registered apps
        params["code_challenge"] = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        params["code_challenge_method"] = "S256"
    return f"{AUTH_URL}?{urlencode(params)}"


def _token_request(db: Session, data: dict) -> dict:
    data = {"client_key": get_secret(db, "TIKTOK_CLIENT_KEY"), "client_secret": get_secret(db, "TIKTOK_CLIENT_SECRET"), **data}
    r = httpx.post(f"{API}/oauth/token/", data=data, timeout=30,
                   headers={"Content-Type": "application/x-www-form-urlencoded"})
    j = r.json()
    if r.status_code != 200 or "access_token" not in j:
        raise TikTokError(f"Token exchange failed: {j.get('error_description') or j.get('error') or r.text[:200]}", j.get("error"))
    return j


def handle_callback(db: Session, code: str, state: str) -> TikTokAccount:
    st = db.get(OAuthState, state)
    if not st or (utcnow() - st.created_at) > timedelta(minutes=15):
        raise TikTokError("Invalid or expired OAuth state (possible CSRF). Start the connection again.", "bad_state")
    data = {"code": code, "grant_type": "authorization_code", "redirect_uri": redirect_uri()}
    if get_settings().environment == "desktop_pkce":
        data["code_verifier"] = st.code_verifier
    tok = _token_request(db, data)
    db.delete(st)
    acc = db.query(TikTokAccount).filter_by(open_id=tok["open_id"]).one_or_none()
    if acc is None:
        _check_account_limit(db, tok["open_id"])
        acc = TikTokAccount(open_id=tok["open_id"], access_token_enc="")
    _apply_token(acc, tok)
    db.add(acc)
    db.commit()
    try:
        refresh_profile(db, acc)
    except TikTokError:
        pass
    audit(db, "tiktok.connect", "tiktok_account", acc.id, {"scopes": acc.scopes})
    db.commit()
    return acc


def _apply_token(acc: TikTokAccount, tok: dict) -> None:
    now = utcnow()
    acc.access_token_enc = encrypt(tok["access_token"])
    if tok.get("refresh_token"):
        acc.refresh_token_enc = encrypt(tok["refresh_token"])
    acc.access_expires_at = now + timedelta(seconds=int(tok.get("expires_in", 86400)))
    if tok.get("refresh_expires_in"):
        acc.refresh_expires_at = now + timedelta(seconds=int(tok["refresh_expires_in"]))
    acc.scopes = tok.get("scope", acc.scopes or "")


def access_token(db: Session, acc: TikTokAccount) -> str:
    if acc.access_expires_at and acc.access_expires_at - utcnow() < timedelta(minutes=5):
        if not acc.refresh_token_enc:
            raise TikTokError("TikTok session expired; reconnect the account", "expired")
        tok = _token_request(db, {"grant_type": "refresh_token", "refresh_token": decrypt(acc.refresh_token_enc)})
        _apply_token(acc, tok)
        db.commit()
    return decrypt(acc.access_token_enc)


def disconnect(db: Session) -> bool:
    acc = get_account(db)
    if not acc:
        return False
    try:
        httpx.post(f"{API}/oauth/revoke/", timeout=20, data={
            "client_key": get_secret(db, "TIKTOK_CLIENT_KEY"), "client_secret": get_secret(db, "TIKTOK_CLIENT_SECRET"),
            "token": decrypt(acc.access_token_enc)})
    except Exception:
        pass  # still remove local tokens
    audit(db, "tiktok.disconnect", "tiktok_account", acc.id)
    db.delete(acc)
    db.commit()
    return True


# ---------------------------------------------------------------- API helpers
# TikTok error codes a creator can act on, said plainly (the code is kept on TikTokError.code).
PLAIN_ERRORS = {
    "unaudited_client_can_only_post_to_private_accounts":
        "Until TikTok has reviewed Mindalgi, it only accepts posts to private TikTok accounts, set to Only me. "
        "In the TikTok app: Profile → menu → Settings and privacy → Privacy → turn on Private account, then "
        "queue the video again with \"Who can see this post\" set to Only me.",
    "spam_risk_too_many_posts": "TikTok's daily posting limit for this account is reached. Try again tomorrow.",
    "spam_risk_user_banned_from_posting": "TikTok isn't allowing this account to post right now.",
    "privacy_level_option_mismatch": "That privacy option isn't available for this account any more. "
                                     "Queue it again and choose from the current options.",
}


def _call(db: Session, acc: TikTokAccount, method: str, path: str, *, params=None, json=None) -> dict:
    tok = access_token(db, acc)
    r = httpx.request(method, f"{API}{path}", params=params, json=json, timeout=60,
                      headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json; charset=UTF-8"})
    try:
        j = r.json()
    except ValueError:
        raise TikTokError(f"TikTok returned HTTP {r.status_code}", retryable=r.status_code >= 500)
    err = j.get("error") or {}
    if r.status_code >= 400 or (err.get("code") not in (None, "ok")):
        code = err.get("code") or str(r.status_code)
        raise TikTokError(PLAIN_ERRORS.get(code) or f"TikTok {code}: {err.get('message', '')}", code,
                          retryable=r.status_code in (429, 500, 502, 503, 504) or code in ("rate_limit_exceeded", "internal_error"))
    return j.get("data") or {}


def refresh_profile(db: Session, acc: TikTokAccount) -> TikTokAccount:
    u = _call(db, acc, "GET", "/user/info/", params={"fields": USER_FIELDS}).get("user", {})
    for f in ("display_name", "username", "avatar_url", "follower_count", "following_count", "likes_count", "video_count"):
        if f in u:
            setattr(acc, f, u[f])
    db.add(AccountSnapshot(follower_count=acc.follower_count, likes_count=acc.likes_count, video_count=acc.video_count))
    db.commit()
    return acc


def creator_info(db: Session, acc: TikTokAccount) -> dict:
    """Must be queried before each Direct Post (privacy options, max duration, posting allowed)."""
    return _call(db, acc, "POST", "/post/publish/creator_info/query/", json={})


SCOPE_FEATURES = {
    "video.upload": "Send videos to your TikTok inbox as drafts (you finish posting in the app)",
    "video.publish": "Direct Post from Mindalgi (private-only until TikTok audits your app)",
    "user.info.basic": "Read your display name and avatar",
    "user.info.profile": "Read your username and profile details",
    "user.info.stats": "Read follower, like and video counts (profile analytics)",
    "video.list": "Read your public videos with views/likes/comments/shares (video analytics)",
}


def granted_scopes(acc: TikTokAccount | None) -> set[str]:
    return {x.strip() for x in (acc.scopes or "").replace(" ", ",").split(",") if x.strip()} if acc else set()


def capabilities(db: Session) -> dict:
    """What this connection can ACTUALLY do, from the scopes TikTok granted plus a live creator_info query."""
    acc = get_account(db)
    granted = granted_scopes(acc)
    out = {"configured": configured(db), "connected": bool(acc), "scopes_requested": SCOPES,
           "scopes_granted": sorted(granted),
           "features": [{"scope": s, "description": d, "granted": s in granted} for s, d in SCOPE_FEATURES.items()],
           "can_direct_post": "video.publish" in granted, "can_upload_draft": "video.upload" in granted,
           "can_read_video_metrics": "video.list" in granted, "creator_info": None, "creator_info_error": None,
           "app_reviewed": bool(get_setting(db, "tiktok_platform").get("app_reviewed"))}
    out["review_pending"] = not out["app_reviewed"]
    out["recommended_mode"] = "direct" if out["can_direct_post"] else "draft" if out["can_upload_draft"] else "manual"
    if acc and out["can_direct_post"]:
        try:
            info = creator_info(db, acc)
            out["creator_info"] = {k: info.get(k) for k in ("creator_nickname", "creator_username", "privacy_level_options",
                                                             "comment_disabled", "duet_disabled", "stitch_disabled",
                                                             "max_video_post_duration_sec")}
        except Exception as e:  # report, don't guess
            out["creator_info_error"] = str(e)[:300]
    out["notes"] = [
        "Scopes come from TikTok's token response, so this list shows what TikTok actually approved for your app.",
        "Until TikTok approves the app's audit, Direct Post only works to private TikTok accounts with posts set to "
        "Only me (SELF_ONLY). TikTok doesn't report audit status, so turn on 'TikTok has approved Mindalgi' here "
        "once it does.",
        "Drafts (video.upload) land in your TikTok inbox; you add sounds/edits and post from the app.",
    ]
    return out


def _chunk_plan(size: int) -> tuple[int, int]:
    # Up to MAX_CHUNK (64 MB) goes in one piece, and then TikTok wants chunk_size == video_size; a single
    # chunk declared smaller than the file is refused ("The chunk size is invalid").
    if size <= MAX_CHUNK:
        return size, 1
    chunk = min(MAX_CHUNK, max(MIN_CHUNK, 10 * 1024 * 1024))
    return chunk, max(1, size // chunk)


def upload_video(db: Session, *, path: str, caption: str, mode: str, privacy_level: str = "SELF_ONLY",
                 disable_comment: bool = True, disable_duet: bool = True, disable_stitch: bool = True,
                 brand_organic: bool = False, brand_content: bool = False, duration_s: float | None = None,
                 is_aigc: bool = True, cover_ms: int = 600) -> str:
    """mode='direct' (video.publish) or 'draft' (video.upload -> creator's inbox). Returns publish_id."""
    acc = get_account(db)
    if not acc:
        raise TikTokError("No TikTok account connected", "not_connected")
    granted = granted_scopes(acc)
    need = "video.publish" if mode == "direct" else "video.upload"
    if granted and need not in granted:
        raise TikTokError(f"TikTok did not grant the {need} scope to this app; use "
                          f"{'draft' if need == 'video.publish' and 'video.upload' in granted else 'manual'} mode instead", "scope")
    with open(path, "rb") as f:
        data = f.read()
    size = len(data)
    chunk, count = _chunk_plan(size)
    file_source = {"source": "FILE_UPLOAD", "video_size": size, "chunk_size": chunk, "total_chunk_count": count}
    # TikTok's guidelines: a video already on our server is pulled by TikTok from a URL under our verified prefix,
    # not uploaded. FILE_UPLOAD stays as the fallback (and for an admin who sets publishing.media_transfer="file").
    source = file_source
    if (get_setting(db, "publishing") or {}).get("media_transfer", "pull") == "pull":
        try:
            source = {"source": "PULL_FROM_URL", "video_url": pull_links.url_for(media.rel(Path(path)))}
        except ValueError:
            pass  # not a file in the media store (nothing a link could serve): upload it
    if mode == "direct":
        info = creator_info(db, acc)
        opts = info.get("privacy_level_options") or []
        if opts and privacy_level not in opts:
            raise TikTokError(f"Privacy level {privacy_level} not allowed for this account; options: {opts}", "privacy")
        limit = info.get("max_video_post_duration_sec")
        if limit and duration_s and duration_s > limit:
            raise TikTokError(f"This video is {duration_s:.0f}s; this TikTok account can post up to {limit}s.", "duration")
        if brand_content and privacy_level == "SELF_ONLY":
            raise TikTokError("Branded content visibility cannot be set to private.", "privacy")
        body = {"post_info": {"title": caption[:2200], "privacy_level": privacy_level,
                              # an interaction the creator has turned off in TikTok stays off
                              "disable_comment": disable_comment or bool(info.get("comment_disabled")),
                              "disable_duet": disable_duet or bool(info.get("duet_disabled")),
                              "disable_stitch": disable_stitch or bool(info.get("stitch_disabled")),
                              "video_cover_timestamp_ms": cover_ms,
                              "brand_content_toggle": brand_content, "brand_organic_toggle": brand_organic,
                              "is_aigc": is_aigc},
                "source_info": source}
        init_path = "/post/publish/video/init/"
    else:
        body, init_path = {"source_info": source}, "/post/publish/inbox/video/init/"
    try:
        init = _call(db, acc, "POST", init_path, json=body)
    except TikTokError as e:
        if source["source"] != "PULL_FROM_URL" or e.code not in PULL_FALLBACK_CODES:
            raise
        body["source_info"] = source = file_source  # URL prefix not verified (yet): upload the file instead
        init = _call(db, acc, "POST", init_path, json=body)
    publish_id = init["publish_id"]
    if source["source"] == "PULL_FROM_URL":
        audit(db, "tiktok.upload", "tiktok", publish_id, {"mode": mode, "privacy": privacy_level, "bytes": size,
                                                          "transfer": "pull"}, actor="system")
        db.commit()
        return publish_id
    upload_url = init["upload_url"]
    for i in range(count):
        start = i * chunk
        end = size - 1 if i == count - 1 else start + chunk - 1
        part = data[start:end + 1]
        r = httpx.put(upload_url, content=part, timeout=300, headers={
            "Content-Type": "video/mp4", "Content-Length": str(len(part)), "Content-Range": f"bytes {start}-{end}/{size}"})
        if r.status_code not in (200, 201, 206):
            raise TikTokError(f"Chunk {i + 1}/{count} upload failed: HTTP {r.status_code}", retryable=r.status_code >= 500)
    audit(db, "tiktok.upload", "tiktok", publish_id, {"mode": mode, "privacy": privacy_level, "bytes": size,
                                                      "transfer": "file"}, actor="system")
    db.commit()
    return publish_id


def publish_status(db: Session, publish_id: str) -> dict:
    """status: PROCESSING_UPLOAD | PROCESSING_DOWNLOAD | SEND_TO_USER_INBOX | PUBLISH_COMPLETE | FAILED"""
    acc = get_account(db)
    if not acc:
        raise TikTokError("No TikTok account connected", "not_connected")
    return _call(db, acc, "POST", "/post/publish/status/fetch/", json={"publish_id": publish_id})


def list_videos(db: Session, max_pages: int = 5) -> list[dict]:
    acc = get_account(db)
    if not acc:
        raise TikTokError("No TikTok account connected", "not_connected")
    out, cursor = [], None
    for _ in range(max_pages):
        body = {"max_count": 20}
        if cursor:
            body["cursor"] = cursor
        d = _call(db, acc, "POST", "/video/list/", params={"fields": VIDEO_FIELDS}, json=body)
        out += d.get("videos", [])
        if not d.get("has_more"):
            break
        cursor = d.get("cursor")
    return out


def query_videos(db: Session, video_ids: list[str]) -> list[dict]:
    acc = get_account(db)
    if not acc or not video_ids:
        return []
    out = []
    for i in range(0, len(video_ids), 20):
        d = _call(db, acc, "POST", "/video/query/", params={"fields": VIDEO_FIELDS},
                  json={"filters": {"video_ids": video_ids[i:i + 20]}})
        out += d.get("videos", [])
    return out


def chunks_for(size: int) -> int:  # exposed for tests
    return _chunk_plan(size)[1]


