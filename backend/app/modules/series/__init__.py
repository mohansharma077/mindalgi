"""Series: a faceless, narrated video series that drafts a new episode on a schedule.

Set up once (topic, art style, captions, narrator, music, length, days and time). Before each planned time
Mindalgi writes the episode with Claude, makes the scene art, voices, captions and renders it, then asks the
creator to review it. Nothing is ever posted without the creator's approval on TikTok's posting screen.
Shares Mindalgi's accounts, credits, plans, job queue and renderer. Nothing heavy is imported here.
"""
from functools import lru_cache


@lru_cache(maxsize=1)
def manifest():
    from .. import Module
    from . import router, service

    return Module(key="series", name="Series", studio_routers=[router.router],
                  jobs={"series_episode": service.run_job})
