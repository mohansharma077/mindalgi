"""Series API: the wizard's catalogue, creating and editing series, episodes, voice previews, estimates."""
from __future__ import annotations

import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from functools import lru_cache

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ... import tenancy, worker
from ...db import get_db
from ...models import Asset, Script, Video
from ...routers.common import media_url
from ...security import audit
from ...services import billing, llm, media
from . import catalog, service
from .models import Series

router = APIRouter(prefix="/api")


def _404():
    raise HTTPException(404, "Series not found")


class SeriesIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    niche: str
    niche_custom: str = Field(default="", max_length=600)
    art_style: str
    caption_style: str
    voice_style: str
    music_moods: list[str] = Field(default_factory=list, max_length=7)
    music_asset_ids: list[int] = Field(default_factory=list, max_length=20)
    glitch: bool = False
    motion_hook: bool = False
    length: str = "short"
    post_time: str = "18:00"
    timezone: str = "Europe/London"
    days: list[int] = Field(default_factory=lambda: [0, 1, 2, 3, 4, 5, 6])
    active: bool = True


class SeriesPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    niche_custom: str | None = Field(default=None, max_length=600)
    art_style: str | None = None
    caption_style: str | None = None
    voice_style: str | None = None
    music_moods: list[str] | None = None
    music_asset_ids: list[int] | None = None
    glitch: bool | None = None
    motion_hook: bool | None = None
    length: str | None = None
    post_time: str | None = None
    timezone: str | None = None
    days: list[int] | None = None
    active: bool | None = None


def _validate(db: Session, d: dict) -> dict:
    from ...providers.voice import VOICE_STYLES

    if "niche" in d and d["niche"] != "custom" and d["niche"] not in catalog.NICHES:
        raise HTTPException(400, "Choose a topic")
    if d.get("niche") == "custom" and len((d.get("niche_custom") or "").strip()) < 12:
        raise HTTPException(400, "Describe your topic in a sentence or two")
    for key, table, what in (("art_style", catalog.ART_STYLES, "art style"),
                             ("caption_style", catalog.CAPTION_STYLES, "caption style"),
                             ("voice_style", VOICE_STYLES, "narrator"), ("length", catalog.LENGTHS, "length")):
        if key in d and d[key] is not None and d[key] not in table:
            raise HTTPException(400, f"Choose a {what}")
    if d.get("music_moods") is not None:
        bad = [m for m in d["music_moods"] if m not in catalog.MUSIC_MOODS]
        if bad:
            raise HTTPException(400, f"Unknown music mood: {bad[0]}")
    if d.get("music_asset_ids"):
        ok = {a.id for a in db.query(Asset).filter(Asset.kind == "music", Asset.id.in_(d["music_asset_ids"])).all()}
        if set(d["music_asset_ids"]) - ok:
            raise HTTPException(400, "One of the music tracks isn't in your library")
    if d.get("music_moods") == [] and not d.get("music_asset_ids"):
        d["music_moods"] = ["mystery"]
    if d.get("post_time") is not None and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", d["post_time"]):
        raise HTTPException(400, "Post time must look like 18:00")
    if d.get("timezone") is not None:
        try:
            ZoneInfo(d["timezone"])
        except (ZoneInfoNotFoundError, ValueError):
            raise HTTPException(400, "Unknown time zone") from None
    if d.get("days") is not None:
        d["days"] = sorted({int(x) for x in d["days"] if 0 <= int(x) <= 6})
        if not d["days"]:
            raise HTTPException(400, "Pick at least one day")
    if d.get("motion_hook"):
        ws = tenancy.current(db)
        if ws is not None and not billing.effective_plan(db, ws).premium_models:
            raise HTTPException(403, {"plan_limit": True, "message": "The moving first scene is part of the Creator "
                                                                     "Pro plan and above."})
    return d


def _out(db: Session, s: Series) -> dict:
    post = service.next_post_time(s) if s.active else None
    vids = {v.id: v for v in db.query(Video).filter(Video.id.in_([e.get("video_id") for e in s.episodes or []
                                                                  if e.get("video_id")])).all()}
    scripts = {x.id: x for x in db.query(Script).filter(Script.id.in_([v.script_id for v in vids.values()])).all()}
    eps = []
    for e in reversed(s.episodes or []):
        v = vids.get(e.get("video_id"))
        sc = scripts.get(v.script_id) if v else None
        eps.append({**e, "video": {"id": v.id, "status": v.status, "url": media_url(v.path),
                                   "thumbnail_url": media_url(v.thumbnail_path), "duration_s": v.duration_s,
                                   "placeholder": v.uses_placeholder_media, "title": e.get("title"),
                                   "caption": sc.tiktok_caption if sc else None,
                                   "hashtags": (sc.hashtags if sc else None) or [], "ai_generated": True}
                    if v else None})
    return {"id": s.id, "name": s.name, "niche": s.niche, "niche_custom": s.niche_custom,
            "niche_name": (catalog.NICHES.get(s.niche) or {}).get("name", "Your own topic"),
            "art_style": s.art_style, "caption_style": s.caption_style, "voice_style": s.voice_style,
            "music_moods": s.music_moods, "music_asset_ids": s.music_asset_ids, "glitch": s.glitch,
            "motion_hook": s.motion_hook, "length": s.length, "post_time": s.post_time, "timezone": s.timezone,
            "days": s.days, "active": s.active, "next_post_at": post.isoformat() + "Z" if post else None,
            "next_run_at": s.next_run_at.isoformat() + "Z" if s.next_run_at else None,
            "episode_count": s.episode_count, "last_error": s.last_error, "episodes": eps,
            "making": any(e.get("status") == "making" for e in s.episodes or [])}


@router.get("/series/catalog")
def get_catalog(db: Session = Depends(get_db)):
    av = media.availability(db)
    return {**catalog.public(), "writing_available": llm.available(db), "images_available": av["ai_images"],
            "voice_provider": media.resolve_provider(db, "voice")}


@router.post("/series/estimate")
def estimate(body: dict, db: Session = Depends(get_db)):
    return service.estimate(db, body.get("length", "short"), bool(body.get("motion_hook")))


@router.get("/series")
def list_series(db: Session = Depends(get_db)):
    return [_out(db, s) for s in db.query(Series).order_by(Series.id.desc()).all()]


@router.get("/series/{sid}")
def get_series(sid: int, db: Session = Depends(get_db)):
    return _out(db, db.get(Series, sid) or _404())


@router.post("/series")
def create_series(body: SeriesIn, db: Session = Depends(get_db)):
    d = _validate(db, body.model_dump())
    if db.query(Series).count() >= 20:
        raise HTTPException(400, "A workspace can have up to 20 series")
    s = Series(**d)
    db.add(s)
    service.plan_next(s)
    db.commit()
    audit(db, "series.create", "series", s.id, {"niche": s.niche, "art": s.art_style})
    db.commit()
    return _out(db, s)


@router.patch("/series/{sid}")
def update_series(sid: int, body: SeriesPatch, db: Session = Depends(get_db)):
    s = db.get(Series, sid) or _404()
    d = _validate(db, {k: v for k, v in body.model_dump().items() if v is not None})
    for k, v in d.items():
        setattr(s, k, v)
    service.plan_next(s)
    db.commit()
    return _out(db, s)


@router.delete("/series/{sid}")
def delete_series(sid: int, db: Session = Depends(get_db)):
    """Stops the series. Episodes already made stay in the Content Library."""
    s = db.get(Series, sid) or _404()
    db.delete(s)
    audit(db, "series.delete", "series", sid, {"episodes": s.episode_count})
    db.commit()
    return {"ok": True}


@router.post("/series/{sid}/run")
def run_now(sid: int, db: Session = Depends(get_db)):
    """Make the next episode now instead of waiting for the schedule."""
    s = db.get(Series, sid) or _404()
    try:
        service.start_episode(db, s, planned_for=service.next_post_time(s), manual=True)
    except service.SeriesError as e:
        raise HTTPException(400, str(e)) from e
    worker.kick()
    return _out(db, s)


@router.post("/series/voice-preview/{voice}")
def voice_preview(voice: str, db: Session = Depends(get_db)):
    """A short sample of a narrator (free voices cost nothing; paid ones are a fraction of a penny, then cached)."""
    from ...providers.voice import VOICE_STYLES

    if voice not in VOICE_STYLES:
        raise HTTPException(404, "Unknown narrator")
    text = ("Two thousand years ago, a stranger walked into the city with a secret. "
            "By sunrise, everything had changed.")
    try:
        a = media.voice_line(db, text=text, style=voice, script_id=None, scene_index=None, confirmed=True)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, f"Couldn't make a preview: {e}") from e
    return {"url": media_url(a.path), "provider": a.provider}


@lru_cache(maxsize=8)
def _mood_sample(mood: str) -> bytes:
    from ...providers import audio_synth

    return audio_synth.to_wav_bytes(audio_synth.ambient_bed(12.0, mood=mood, seed=11))


@router.get("/series/music-preview/{mood}")
def music_preview(mood: str):
    """12 seconds of a generated mood (made on our server, free)."""
    if mood not in catalog.MUSIC_MOODS:
        raise HTTPException(404, "Unknown mood")
    return Response(_mood_sample(mood), media_type="audio/wav", headers={"Cache-Control": "private, max-age=86400"})
