"""Series episodes: pick the next topic, write it, make it, and hand it to the creator for review.

One job per episode ("series_episode"):
  1. Claude picks the next topic for the series, avoiding every earlier episode, and outlines it (cheap model).
  2. The normal script writer turns that into scenes in the series' art style and length.
  3. The normal renderer voices, illustrates, captions, scores and encodes it with the series' choices.
  4. The creator is notified to review it and schedule it on TikTok's posting screen. Nothing posts by itself.
All AI calls go through the usual cost guards (credits, plan limits, platform budget).
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from ...models import Idea, Notification, Video, utcnow
from ...security import audit
from ...services import costs, credits, llm, scripts
from ...services import render as render_svc
from . import catalog
from .models import Series


class SeriesError(Exception):
    pass


# ---------------------------------------------------------------- schedule
def next_post_time(s: Series, after: datetime | None = None) -> datetime | None:
    """The next planned post time (UTC, naive) strictly after `after`, on one of the series' days."""
    if not s.days:
        return None
    tz = ZoneInfo(s.timezone or "UTC")
    now_local = (after or utcnow()).replace(tzinfo=ZoneInfo("UTC")).astimezone(tz)
    hh, mm = (int(x) for x in (s.post_time or "18:00").split(":"))
    for add in range(0, 8):
        day = (now_local + timedelta(days=add)).date()
        if day.weekday() not in s.days:
            continue
        at = datetime(day.year, day.month, day.day, hh, mm, tzinfo=tz)
        if at > now_local:
            return at.astimezone(ZoneInfo("UTC")).replace(tzinfo=None)
    return None


def plan_next(s: Series, after: datetime | None = None) -> None:
    """Set when the next episode should start: RENDER_LEAD_H before its post time (or now, if that's past)."""
    now = after or utcnow()
    post = next_post_time(s, now + timedelta(hours=catalog.RENDER_LEAD_H))  # posts we can still prepare in time
    s.next_run_at = (post - timedelta(hours=catalog.RENDER_LEAD_H)) if (post and s.active) else None


def due(db: Session) -> list[Series]:
    return db.query(Series).filter(Series.active.is_(True), Series.next_run_at.isnot(None),
                                   Series.next_run_at <= utcnow()).all()


def start_episode(db: Session, s: Series, *, planned_for: datetime | None = None, manual: bool = False):
    """Queue one episode (the scheduler, or the creator's 'Make one now')."""
    from ... import worker
    from ...models import Job

    running = [j for j in db.query(Job).filter(Job.kind == "series_episode", Job.status.in_(["queued", "running"])).all()
               if (j.payload or {}).get("series_id") == s.id]
    if running:
        raise SeriesError("An episode of this series is already being made. Wait for it to finish.")
    if not llm.available(db):
        raise SeriesError("Series need Claude to write episodes, and AI writing is switched off right now.")
    job = worker.enqueue(db, "series_episode", {"series_id": s.id, "manual": manual,
                                                "planned_for": planned_for.isoformat() if planned_for else None},
                         max_attempts=1)
    return job


# ---------------------------------------------------------------- the episode
TOPIC_SYSTEM = ("You plan episodes for a faceless short-video series on TikTok. You pick ONE new episode topic that "
                "fits the series and has not been covered before, and outline it. Accuracy matters: for factual "
                "series only use well-documented facts. Never pick a topic about a private individual. "
                "Return JSON only.")
TOPIC_PROMPT = """Series: {name}
Topic area: {area}
Guidance: {guidance}
Length: about {seconds} seconds of narration.

Already covered (do NOT repeat these or near-duplicates):
{history}

Return JSON:
{{"title": "short episode title", "concept": "what this episode is about, 1-2 sentences",
  "hook": "the first spoken line: a surprising, specific opening that makes people stay",
  "storyline": "the beats of the story in order, 3-6 short sentences",
  "payoff": "the satisfying ending or reveal",
  "comment_question": "one question viewers can answer in the comments"}}"""


def _topic(db: Session, s: Series) -> dict:
    niche = catalog.NICHES.get(s.niche)
    area = s.niche_custom.strip() if s.niche == "custom" else niche["description"]
    guidance = ("Follow the creator's description. Keep facts accurate and say when something is a story."
                if s.niche == "custom" else niche["guidance"])
    history = "\n".join(f"- {e['title']}" for e in (s.episodes or [])[-80:] if e.get("title")) or "- (none yet)"
    res = llm.complete_json(db, system=TOPIC_SYSTEM,
                            prompt=TOPIC_PROMPT.format(name=s.name, area=area, guidance=guidance, history=history,
                                                       seconds=catalog.LENGTHS[s.length]["seconds"]),
                            tier="cheap", max_tokens=1500, operation="series_topic", confirmed=True)
    d = res.data or {}
    if not d.get("title") or not d.get("hook"):
        raise SeriesError("Claude didn't return a usable episode topic. Try again.")
    return d


def _episode(s: Series, **kw) -> dict:
    e = {"at": utcnow().isoformat(timespec="seconds"), "status": "making", **kw}
    s.episodes = [*(s.episodes or []), e]
    return e


def _update_episode(db: Session, s: Series, idx: int, **kw) -> None:
    eps = [dict(x) for x in (s.episodes or [])]
    eps[idx].update(kw)
    s.episodes = eps
    db.commit()


def run_job(db: Session, kind: str, p: dict, progress) -> dict:
    s = db.get(Series, p["series_id"])
    if not s:
        return {"skipped": "series deleted"}
    planned = p.get("planned_for")
    _episode(s, title=None, planned_for=planned, manual=bool(p.get("manual")))
    idx = len(s.episodes) - 1
    db.commit()
    charged = 0.0
    video = None
    try:
        progress("Choosing the next topic")
        topic = _topic(db, s)
        art = catalog.ART_STYLES.get(s.art_style, catalog.ART_STYLES["cinematic_real"])
        idea = Idea(title=topic["title"][:300], concept=topic.get("concept", ""), hook=topic.get("hook", ""),
                    storyline=topic.get("storyline", ""), payoff=topic.get("payoff", ""),
                    comment_opportunity=topic.get("comment_question", ""),
                    territory=(catalog.NICHES.get(s.niche) or {}).get("name", "Custom")[:100],
                    visual_style=art["name"],
                    visual_direction=art["prompt"], est_duration_s=catalog.LENGTHS[s.length]["seconds"],
                    status="approved", generated_by=f"series:{s.id}")
        db.add(idea)
        db.commit()
        _update_episode(db, s, idx, title=idea.title, idea_id=idea.id)

        progress("Writing the script")
        script = scripts.generate_script(db, idea, approach={"visual_style": art["prompt"]}, brand_look=False,
                                         duration=catalog.LENGTHS[s.length]["seconds"], confirmed=True)
        _update_episode(db, s, idx, script_id=script.id)

        # rendering on our servers costs credits per output minute, like any render (refunded if it fails)
        video = Video(script_id=script.id, idea_id=idea.id, edit_style="cinematic", variant="A",
                      video_mode="hero" if s.motion_hook else "free")
        db.add(video)
        db.flush()
        from ... import tenancy

        if tenancy.current(db) is not None:
            from ...services import permissions

            permissions.require_quota(db, tenancy.current(db), "renders_per_month", 1)
            charged = credits.render_cost(db, catalog.LENGTHS[s.length]["seconds"])
            credits.charge(db, charged, "video_render", f"Series “{s.name}”: render episode video #{video.id}",
                           "video", video.id)
        db.commit()
        _update_episode(db, s, idx, video_id=video.id)
        moods = s.music_moods or ["mystery"]
        music_id = random.choice(s.music_asset_ids) if s.music_asset_ids else None
        render_svc.render_video(db, video, video_mode=video.video_mode, voice_style=s.voice_style,
                                caption_style=s.caption_style, music_mood=random.choice(moods),
                                music_asset_id=music_id, glitch=s.glitch, confirmed=True, progress=progress)
        if video.status != "rendered":
            raise SeriesError("The video didn't pass its quality check after rendering.")
        when = ""
        if planned:
            tz = ZoneInfo(s.timezone or "UTC")
            local = datetime.fromisoformat(planned).replace(tzinfo=ZoneInfo("UTC")).astimezone(tz)
            when = f" for {local.strftime('%a %d %b, %H:%M')}"
        _update_episode(db, s, idx, status="ready")
        s.episode_count = (s.episode_count or 0) + 1
        s.last_error = None
        db.add(Notification(title=f"New episode of “{s.name}” is ready to review{when}",
                            body=idea.title, level="action", link=f"/series?id={s.id}"))
        audit(db, "series.episode", "series", s.id, {"video_id": video.id, "script_id": script.id}, actor="system")
        db.commit()
        return {"video_id": video.id, "status": "ready"}
    except Exception as e:  # noqa: BLE001 - record it on the series, refund the render, tell the creator
        db.rollback()
        s = db.get(Series, p["series_id"])
        msg = str(e)[:400] or e.__class__.__name__
        if isinstance(e, (costs.BudgetExceeded, costs.PlanLimit, credits.InsufficientCredits)):
            msg = f"Paused for now: {msg}"
        if charged and video is not None:
            credits.refund(db, charged, f"Refund: series episode video #{video.id} failed", "video", video.id)
        _update_episode(db, s, idx, status="failed", error=msg)
        s.last_error = msg
        db.add(Notification(title=f"An episode of “{s.name}” couldn't be made", body=msg, level="warning",
                            link=f"/series?id={s.id}"))
        db.commit()
        raise


# ---------------------------------------------------------------- cost estimate (shown before saving)
def estimate(db: Session, s_length: str, motion_hook: bool) -> dict:
    """Rough per-episode cost from the prices in use; real charges come from each call's usage."""
    from ...services import media, plans
    from ...providers import images as img_p, voice as vop

    secs = catalog.LENGTHS.get(s_length, catalog.LENGTHS["short"])["seconds"]
    scenes = 8 if secs < 50 else 12
    llm_usd = 0.085 if secs < 50 else 0.11  # measured on live episodes: topic (Haiku) + script (Sonnet) $0.06-0.08
    img_provider = media.resolve_provider(db, "image")
    img_usd = 0.0 if img_provider == "local" else costs.estimate_media(img_p.PROVIDERS[img_provider][2], scenes)
    v_provider = media.resolve_provider(db, "voice")
    voice_usd = 0.0 if v_provider == "local" else costs.estimate_media(vop.PROVIDERS[v_provider][2], secs * 15 / 1000)
    usd = llm_usd + img_usd + voice_usd
    render_credits = credits.render_cost(db, secs)
    return {"usd": round(usd, 3), "credits": plans.credits_for_usd(db, usd) + render_credits,
            "render_credits": render_credits, "image_provider": img_provider, "voice_provider": v_provider,
            "placeholder_images": img_provider == "local", "motion_hook_extra": bool(motion_hook)}
