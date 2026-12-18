"""Public, signed, short-lived video links for TikTok's PULL_FROM_URL (see services/pull_links.py)."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from ..services import pull_links

router = APIRouter(prefix="/api")


@router.api_route("/pull/{token}/video.mp4", methods=["GET", "HEAD"], include_in_schema=False)
def pull_video(token: str):
    p = pull_links.resolve(token)
    if p is None:
        raise HTTPException(404, "Link expired or not found")
    # no-store: Cloudflare and browsers must not keep a copy past the link's lifetime
    return FileResponse(p, media_type="video/mp4", headers={"Cache-Control": "no-store, private"})
