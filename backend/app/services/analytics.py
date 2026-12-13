"""Performance analytics: collect real metrics, compare against the account's own baseline, find patterns.

Only metrics that actually exist are shown. The Display API gives views/likes/comments/shares;
saves, watch time, completion and retention must be entered from TikTok Studio (source='manual').
"""
from __future__ import annotations

import statistics
from collections import defaultdict
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from ..models import AccountSnapshot, Idea, Publication, Script, Video, VideoMetric, utcnow
from . import tiktok
from .app_settings import get_setting


def latest_metric(db: Session, pub_id: int) -> VideoMetric | None:
    return db.query(VideoMetric).filter_by(publication_id=pub_id).order_by(VideoMetric.captured_at.desc()).first()


def sync(db: Session) -> dict:
    """Pull current stats for every published video that has a TikTok id."""
    if not tiktok.get_account(db):
        return {"status": "not_connected", "updated": 0}
    pubs = db.query(Publication).filter(Publication.tiktok_video_id.isnot(None)).all()
    by_id = {p.tiktok_video_id: p for p in pubs}
    vids = tiktok.query_videos(db, list(by_id))
    for v in vids:
        p = by_id.get(str(v.get("id")))
        if not p:
            continue
        p.share_url = p.share_url or v.get("share_url")
        db.add(VideoMetric(publication_id=p.id, views=v.get("view_count"), likes=v.get("like_count"),
                           comments=v.get("comment_count"), shares=v.get("share_count"), source="tiktok_api"))
    try:
        tiktok.refresh_profile(db, tiktok.get_account(db))
    except tiktok.TikTokError:
        pass
    db.commit()
    return {"status": "ok", "updated": len(vids)}


def add_manual(db: Session, pub_id: int, data: dict) -> VideoMetric:
    m = VideoMetric(publication_id=pub_id, source="manual",
                    **{k: data.get(k) for k in ("views", "likes", "comments", "shares", "saves", "avg_watch_time_s",
                                                "completion_rate", "retention_curve", "followers_gained")})
    db.add(m)
    db.commit()
    return m


def _engagement(m: VideoMetric) -> float | None:
    if not m or not m.views:
        return None
    return round(100 * sum(x or 0 for x in (m.likes, m.comments, m.shares, m.saves)) / m.views, 2)


def video_rows(db: Session) -> list[dict]:
    rows = []
    for p in db.query(Publication).filter(Publication.status.in_(["published", "sent_to_drafts"])).all():
        v = db.get(Video, p.video_id)
        s = db.get(Script, v.script_id) if v and v.script_id else None
        idea = db.get(Idea, v.idea_id) if v and v.idea_id else None
        m = latest_metric(db, p.id)
        rows.append({
            "publication_id": p.id, "video_id": v.id if v else None, "title": s.title if s else p.caption[:60],
            "hook": s.hook if s else "", "territory": idea.territory if idea else ("clip" if v and v.source == "clip" else ""), "visual_style": s.visual_style if s else "",
            "edit_style": v.edit_style if v else "", "variant": v.variant if v else "", "duration": v.duration_s if v else None,
            "script_id": v.script_id if v else None, "video_mode": (v.video_mode or "free") if v else None,
            "shots": (v.edit_profile or {}).get("shots") if v else None,
            "avg_shot_s": (v.edit_profile or {}).get("avg_shot_s") if v else None,
            "published_at": p.published_at.isoformat() if p.published_at else None,
            "hour": p.published_at.hour if p.published_at else None, "share_url": p.share_url,
            "thumbnail": v.thumbnail_path if v else None,
            "views": m.views if m else None, "likes": m.likes if m else None, "comments": m.comments if m else None,
            "shares": m.shares if m else None, "saves": m.saves if m else None,
            "avg_watch_time_s": m.avg_watch_time_s if m else None, "completion_rate": m.completion_rate if m else None,
            "retention_curve": m.retention_curve if m else None,
            "engagement_rate": _engagement(m), "metrics_source": m.source if m else None,
            "captured_at": m.captured_at.isoformat() if m else None})
    return rows


def _group(rows: list[dict], key: str, baseline: float) -> list[dict]:
    g = defaultdict(list)
    for r in rows:
        if r["views"] is not None and r.get(key):
            g[r[key]].append(r["views"])
    out = [{"key": k, "videos": len(v), "median_views": statistics.median(v),
            "vs_baseline": round(statistics.median(v) / baseline, 2) if baseline else None} for k, v in g.items()]
    return sorted(out, key=lambda x: -x["median_views"])


def _duration_bucket(d: float | None) -> str | None:
    if d is None:
        return None
    return "<20s" if d < 20 else "20-35s" if d < 35 else "35-50s" if d < 50 else "50-70s" if d < 70 else "70s+"


def _pacing_bucket(avg: float | None) -> str | None:
    if avg is None:
        return None
    return "<2.5s" if avg < 2.5 else "2.5-3.5s" if avg <= 3.5 else ">3.5s"


def ab_tests(rows: list[dict]) -> list[dict]:
    """Variants of the same script that both have views: which hook won (same story, different first line)."""
    by_script = defaultdict(list)
    for r in rows:
        if r["views"] is not None and r.get("script_id"):
            by_script[r["script_id"]].append(r)
    out = []
    for sid, rs in by_script.items():
        if len({r["variant"] for r in rs}) < 2:
            continue
        rs = sorted(rs, key=lambda r: -r["views"])
        win, lose = rs[0], rs[-1]
        lift = round(win["views"] / lose["views"], 2) if lose["views"] else None
        out.append({"script_id": sid, "title": win["title"], "winner": win["variant"], "winner_views": win["views"],
                    "loser": lose["variant"], "loser_views": lose["views"], "lift": lift,
                    "winner_completion": win["completion_rate"], "loser_completion": lose["completion_rate"],
                    "significant": bool(lift and lift >= 1.5 and min(win["views"], lose["views"]) >= 500),
                    "note": "Single pairwise comparison; treat lifts under 1.5x or under 500 views as noise."})
    return out


def summary(db: Session) -> dict:
    rows = video_rows(db)
    with_views = [r for r in rows if r["views"] is not None]
    baseline = statistics.median([r["views"] for r in with_views]) if with_views else 0
    for r in rows:
        r["vs_baseline"] = round(r["views"] / baseline, 2) if baseline and r["views"] is not None else None
        r["duration_bucket"] = _duration_bucket(r["duration"])
        r["pacing"] = _pacing_bucket(r.get("avg_shot_s"))
    outliers_hi = [r for r in with_views if baseline and r["views"] >= 2 * baseline]
    outliers_lo = [r for r in with_views if baseline and r["views"] <= 0.5 * baseline]
    poor_retention = [r for r in rows if r["completion_rate"] is not None and r["completion_rate"] < 0.25]
    snaps = db.query(AccountSnapshot).order_by(AccountSnapshot.captured_at).all()
    followers_gained = (snaps[-1].follower_count - snaps[0].follower_count) if len(snaps) > 1 and snaps[0].follower_count is not None and snaps[-1].follower_count is not None else None
    best = max(with_views, key=lambda r: r["views"], default=None)
    timeline = defaultdict(int)
    for r in with_views:
        if r["published_at"]:
            timeline[r["published_at"][:10]] += r["views"]
    return {
        "published_count": len(rows), "with_metrics": len(with_views),
        "total_views": sum(r["views"] for r in with_views) if with_views else 0,
        "total_likes": sum(r["likes"] or 0 for r in with_views), "total_shares": sum(r["shares"] or 0 for r in with_views),
        "total_comments": sum(r["comments"] or 0 for r in with_views),
        "baseline_median_views": baseline, "best_video": best, "followers_gained": followers_gained,
        "follower_series": [{"t": s.captured_at.isoformat(), "followers": s.follower_count} for s in snaps],
        "videos": sorted(rows, key=lambda r: r["published_at"] or "", reverse=True),
        "by_territory": _group(rows, "territory", baseline), "by_visual_style": _group(rows, "visual_style", baseline),
        "by_edit_style": _group(rows, "edit_style", baseline), "by_duration": _group(rows, "duration_bucket", baseline),
        "by_hook": _group(rows, "hook", baseline)[:10],
        "by_pacing": _group(rows, "pacing", baseline), "by_video_mode": _group(rows, "video_mode", baseline),
        "ab_tests": ab_tests(rows),
        "high_performers": outliers_hi, "low_performers": outliers_lo, "poor_retention": poor_retention,
        "views_timeline": [{"date": k, "views": v} for k, v in sorted(timeline.items())],
        "data_notes": [
            "Views/likes/comments/shares come from the TikTok Display API when connected.",
            "Saves, average watch time, completion rate and retention are not available via the API — enter them from TikTok Studio to unlock retention analysis.",
            "Baseline = median views of your own published videos.",
        ],
    }


def best_posting_times(db: Session) -> dict:
    rows = [r for r in video_rows(db) if r["views"] is not None and r["hour"] is not None]
    cfg = get_setting(db, "publishing")
    if len(rows) < 6:
        return {"source": "fallback", "hours": cfg["fallback_posting_hours"],
                "note": f"Only {len(rows)} published video{'' if len(rows) == 1 else 's'} with metrics; need at least 6 to recommend from your own data. Using your configured fallback hours (UTC)."}
    by_hour = defaultdict(list)
    for r in rows:
        by_hour[r["hour"]].append(r["views"])
    ranked = sorted(by_hour.items(), key=lambda kv: -statistics.median(kv[1]))
    return {"source": "account_data", "hours": [h for h, _ in ranked[:3]],
            "detail": [{"hour": h, "videos": len(v), "median_views": statistics.median(v)} for h, v in ranked],
            "note": "Ranked by median views per posting hour (UTC) on your own videos. Small samples are noisy."}


def weekly_plan(db: Session, start: datetime | None = None) -> list[dict]:
    cfg = get_setting(db, "publishing")
    times = best_posting_times(db)["hours"]
    per_day = max(1, min(int(cfg["videos_per_day_target"]), int(cfg["max_videos_per_day"])))
    start = (start or utcnow()).replace(minute=0, second=0, microsecond=0)
    slots = []
    for d in range(7):
        day = (start + timedelta(days=d)).replace(hour=0)
        for h in sorted(times[:per_day]):
            t = day.replace(hour=int(h))
            if t > utcnow():
                slots.append({"slot": t.isoformat()})
    taken = {p.scheduled_at.replace(minute=0, second=0, microsecond=0).isoformat()
             for p in db.query(Publication).filter(Publication.scheduled_at.isnot(None),
                                                   Publication.status.notin_(["cancelled", "failed"])).all()}
    for s in slots:
        s["taken"] = s["slot"] in taken
    return slots
