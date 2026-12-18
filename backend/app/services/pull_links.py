"""Short-lived public links that let TikTok fetch one finished video (Content Posting API, PULL_FROM_URL).

TikTok's guidelines say: if the video is already on your server, let TikTok pull it from a URL under a prefix you
have verified, instead of uploading the file. Each link names one file, is encrypted with the server's master key
(so the path isn't readable or guessable), and stops working after TTL_S. Nothing else under media is public.
"""
from __future__ import annotations

from pathlib import Path

from cryptography.fernet import InvalidToken

from ..config import get_settings
from ..security import _fernet
from . import media

TTL_S = 2 * 3600  # TikTok usually fetches within minutes; processing can queue, so allow two hours


def url_for(rel: str) -> str:
    """Public URL for media file `rel` (relative to the media root), valid for TTL_S seconds."""
    token = _fernet().encrypt(f"pull:{rel}".encode()).decode()
    return f"{get_settings().public_backend_url.rstrip('/')}/api/pull/{token}/video.mp4"


def resolve(token: str) -> Path | None:
    """The file a token names, or None if the token is forged, expired or the file is gone."""
    try:
        value = _fernet().decrypt(token.encode(), ttl=TTL_S).decode()
    except (InvalidToken, ValueError):
        return None
    if not value.startswith("pull:"):
        return None
    root = media.media_root().resolve()
    p = (root / value[5:]).resolve()
    return p if root in p.parents and p.is_file() and p.suffix.lower() == ".mp4" else None
