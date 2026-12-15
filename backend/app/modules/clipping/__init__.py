"""AI Video Clipper: turns long videos and live streams into ranked, captioned, reframed short clips.

Shares Mindalgi's accounts, workspaces, plans, credits, billing, job queue, storage and admin panel.
Nothing heavy is imported here: app.models imports this package for its tables.
"""
from functools import lru_cache


@lru_cache(maxsize=1)
def manifest():
    from .. import Module
    from . import admin, live, router, service

    return Module(
        key="clipping", name="AI Video Clipper",
        studio_routers=[router.router], admin_routers=[admin.router],
        jobs={k: service.run_job for k in ("clip_ingest", "clip_analyse", "clip_render", "clip_preview")},
        on_start=live.resume_after_restart, on_stop=live.stop_all,
    )
