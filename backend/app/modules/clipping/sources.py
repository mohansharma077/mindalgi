"""Import sources for the AI Video Clipper.

Every way a video can get into the clipper is one entry here, with its status:
  - "available":     works now (file upload, direct file links, HLS streams you are authorised to record)
  - "export_upload": the platform doesn't let third-party apps download its videos (terms of service, and no
                     official media-download API), so a link is refused and the person gets the platform's own
                     way to export their file, which they then upload.
New sources are added by adding an entry (and, for "available" ones, an importer in service.py / live.py).
Admins can switch available sources off in Admin → Clipping.
"""
from __future__ import annotations

import ipaddress
import re
import socket
from urllib.parse import parse_qs, quote, urlparse

import httpx

from sqlalchemy.orm import Session

from ...services.app_settings import get_setting

# Hosts such as Wikimedia refuse anonymous bots: say who is fetching and where to find out more.
USER_AGENT = "Mindalgi-Clipper/1.0 (+https://mindalgi.studio)"

VIDEO_EXT = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi", ".ogv"}


class SourceError(Exception):
    pass


SOURCES: list[dict] = [
    {"key": "upload", "name": "File upload", "status": "available", "kinds": ["recorded"],
     "detail": "MP4, MOV, M4V, MKV, WebM or AVI from your computer."},
    {"key": "direct_url", "name": "Direct video link", "status": "available", "kinds": ["recorded"],
     "detail": "A link that returns the video file itself, e.g. your CDN, cloud storage or podcast host."},
    {"key": "hls", "name": "Live or recorded stream (HLS)", "status": "available", "kinds": ["live", "recorded"],
     "detail": "An unencrypted .m3u8 stream you own or are authorised to record, e.g. from your own streaming "
               "server or encoder. Highlights are detected while it records."},
    {"key": "youtube", "name": "YouTube (videos and live replays)", "status": "export_upload",
     "hosts": ["youtube.com", "youtu.be", "googlevideo.com"], "kinds": ["recorded", "live"],
     "detail": "YouTube Studio → Content → ⋮ next to your video → Download. Live replays appear under Content → Live."},
    {"key": "twitch", "name": "Twitch (VODs and streams)", "status": "export_upload",
     "hosts": ["twitch.tv", "ttvnw.net", "jtvnw.net"], "kinds": ["recorded", "live"],
     "detail": "Creator Dashboard → Content → Video Producer → ⋮ → Download for your own VODs. For live clipping, "
               "point your encoder's second output at an HLS server you control and use that link."},
    {"key": "tiktok", "name": "TikTok", "status": "export_upload",
     "hosts": ["tiktok.com", "tiktokcdn.com", "tiktokv.com"], "kinds": ["recorded"],
     "detail": "In the TikTok app open your video → ⋯ → Save video, or Settings → Account → Download your data."},
    {"key": "instagram", "name": "Instagram", "status": "export_upload",
     "hosts": ["instagram.com", "cdninstagram.com"], "kinds": ["recorded"],
     "detail": "Accounts Center → Your information and permissions → Download your information."},
    {"key": "facebook", "name": "Facebook (videos and live replays)", "status": "export_upload",
     "hosts": ["facebook.com", "fb.watch", "fbcdn.net"], "kinds": ["recorded", "live"],
     "detail": "Meta Business Suite → Content → your video → Download, or Settings → Download your information."},
    {"key": "x", "name": "X / Twitter", "status": "export_upload", "hosts": ["twitter.com", "x.com", "twimg.com"],
     "kinds": ["recorded"], "detail": "Settings → Your account → Download an archive of your data."},
    {"key": "vimeo", "name": "Vimeo", "status": "export_upload", "hosts": ["vimeo.com", "vimeocdn.com"],
     "kinds": ["recorded"], "detail": "On your video page → Download (owner) → choose the original file."},
    {"key": "other_platforms", "name": "Other platforms", "status": "export_upload",
     "hosts": ["dailymotion.com", "kick.com", "rumble.com", "reddit.com", "snapchat.com", "linkedin.com"],
     "kinds": ["recorded"], "detail": "Download your original file from the platform and upload it here."},
]
_BY_KEY = {s["key"]: s for s in SOURCES}


def enabled(db: Session, key: str) -> bool:
    src = _BY_KEY.get(key)
    if not src or src["status"] != "available":
        return False
    return bool((get_setting(db, "clipping_platform").get("sources") or {}).get(key, True))


def catalogue(db: Session) -> list[dict]:
    out = []
    for s in SOURCES:
        d = {k: v for k, v in s.items() if k != "hosts"}
        d["enabled"] = enabled(db, s["key"]) if s["status"] == "available" else False
        out.append(d)
    return out


def require(db: Session, key: str) -> None:
    if not enabled(db, key):
        raise SourceError(f"{_BY_KEY[key]['name']} is switched off right now. Upload the file instead.")


def platform_for(host: str) -> dict | None:
    host = host.lower()
    for s in SOURCES:
        for h in s.get("hosts", []):
            if host == h or host.endswith("." + h):
                return s
    return None


def check_public_url(url: str) -> str:
    """An http(s) link to a public host that isn't a platform we may not download from."""
    u = urlparse(url.strip())
    if u.scheme not in ("http", "https") or not u.hostname:
        raise SourceError("Use an http(s) link that points directly to a video file or stream")
    plat = platform_for(u.hostname)
    if plat:
        raise SourceError(f"{plat['name']} links can't be imported: the platform doesn't allow other apps to "
                          f"download its videos. To use your own video: {plat['detail']} Then upload the file.")
    try:
        addrs = {ai[4][0] for ai in socket.getaddrinfo(u.hostname, None)}
    except socket.gaierror as e:
        raise SourceError(f"Could not resolve {u.hostname}") from e
    for a in addrs:
        ip = ipaddress.ip_address(a.split("%")[0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            raise SourceError("Links to private or local network addresses are not allowed")
    return url.strip()


def is_hls(url: str) -> bool:
    return urlparse(url).path.lower().endswith(".m3u8")


def check_hls_playlist(text: str) -> dict:
    """Refuse encrypted (DRM or AES) streams; report whether the stream is live (no ENDLIST yet)."""
    if not text.lstrip().startswith("#EXTM3U"):
        raise SourceError("That link isn't an HLS playlist (.m3u8)")
    for line in text.splitlines():
        if line.startswith(("#EXT-X-KEY", "#EXT-X-SESSION-KEY")) and "METHOD=NONE" not in line.upper():
            raise SourceError("This stream is encrypted (DRM or AES). Encrypted streams can't be recorded; use an "
                              "unencrypted output from your own encoder, or upload the recording.")
    return {"live": "#EXT-X-ENDLIST" not in text, "master": "#EXT-X-STREAM-INF" in text}


# ---------------------------------------------------------------- pasted platform links
# We never download from these platforms. A pasted link is recognised so the person gets a short guide to
# export their own video with the platform's own tool, plus the video's public title and thumbnail from the
# platform's official oEmbed endpoint (public metadata, meant for embedding: no video data).
_YT_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
OEMBED = {
    "youtube": "https://www.youtube.com/oembed?format=json&url={url}",
    "vimeo": "https://vimeo.com/api/oembed.json?url={url}",
    "tiktok": "https://www.tiktok.com/oembed?url={url}",
}
GUIDES: dict[str, dict] = {
    "youtube": {"action": "Open in YouTube Studio", "steps": [
        "Open the video in YouTube Studio (button below). It opens for the channel that owns it.",
        "Click ⋮ (Options) at the top right, then Download. In the Content list, hover the video → ⋮ → Download also works.",
        "Drop the downloaded MP4 here."]},
    "vimeo": {"action": "Open in Vimeo", "steps": [
        "Open the video's settings on Vimeo (button below).",
        "Choose Download, then the original or highest-quality file.",
        "Drop the file here."]},
    "tiktok": {"action": "Open TikTok", "steps": [
        "In the TikTok app, open your video.",
        "Tap ⋯ or the Share arrow, then Save video.",
        "Move it to this computer, or open Mindalgi on your phone, and drop it here."]},
    "twitch": {"action": "Open Video Producer", "steps": [
        "Open Creator Dashboard → Content → Video Producer (button below).",
        "Find the VOD, click ⋮, then Download.",
        "Drop the downloaded file here."]},
}


def _youtube_id(u) -> str | None:
    host = (u.hostname or "").lower()
    path = [p for p in u.path.split("/") if p]
    cand = None
    if host.endswith("youtu.be") and path:
        cand = path[0]
    elif host.endswith("youtube.com"):
        if path[:1] == ["watch"]:
            cand = (parse_qs(u.query).get("v") or [None])[0]
        elif len(path) >= 2 and path[0] in ("shorts", "live", "embed", "v"):
            cand = path[1]
    return cand if cand and _YT_ID.match(cand) else None


def link_info(url: str) -> dict:
    """What a pasted link is. Platform links get an export guide (and public oEmbed details); others don't."""
    u = urlparse(url.strip())
    if u.scheme not in ("http", "https") or not u.hostname:
        return {"kind": "invalid"}
    plat = platform_for(u.hostname)
    if not plat:
        return {"kind": "hls" if is_hls(url) else "link"}
    key = plat["key"]
    out = {"kind": "platform", "platform": key, "name": plat["name"], "detail": plat["detail"],
           "video_id": None, "open_url": None, "title": None, "thumbnail_url": None, "author": None,
           **GUIDES.get(key, {"action": None, "steps": [plat["detail"], "Then drop the file here."]})}
    if key == "youtube":
        vid = _youtube_id(u)
        out["video_id"] = vid
        out["open_url"] = f"https://studio.youtube.com/video/{vid}/edit" if vid else "https://studio.youtube.com/"
    elif key == "vimeo":
        m = re.search(r"/(\d{5,})", u.path)
        out["video_id"] = m.group(1) if m else None
        out["open_url"] = f"https://vimeo.com/manage/videos/{m.group(1)}" if m else "https://vimeo.com/manage/videos"
    elif key == "twitch":
        out["open_url"] = "https://dashboard.twitch.tv/"
    if key in OEMBED and (key != "youtube" or out["video_id"]):
        try:
            canon = f"https://www.youtube.com/watch?v={out['video_id']}" if key == "youtube" else url.strip()
            r = httpx.get(OEMBED[key].format(url=quote(canon, safe="")), timeout=4,
                          headers={"User-Agent": USER_AGENT}, follow_redirects=True)
            if r.status_code == 200:
                d = r.json()
                out.update(title=(d.get("title") or "")[:300] or None, author=(d.get("author_name") or "")[:200] or None,
                           thumbnail_url=d.get("thumbnail_url") if str(d.get("thumbnail_url", "")).startswith("https://") else None)
        except (httpx.HTTPError, ValueError):
            pass  # details are a nicety; the guide works without them
    return out
