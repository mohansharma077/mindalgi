"""Trend research engine: pulls real signals from legitimate, documented APIs.

Sources (each reports its own status; nothing is fabricated):
  - wikipedia   : Wikimedia top-pageviews API (free, no key) -> what people are curious about right now
  - hackernews  : Hacker News Firebase API (free, no key)    -> emerging science/tech conversations
  - youtube     : YouTube Data API v3 mostPopular (key)       -> what's trending in video (Science/Education)
  - newsapi     : NewsAPI top headlines (key)                 -> emerging news in science/tech/health
  - tiktok_research : TikTok Research API (requires TikTok approval) -> only if you were granted access
TikTok's own trending lists (Creative Center) have no public API, so they are NOT scraped;
the UI links to them for manual review instead.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy.orm import Session

from ..models import TrendSignal
from ..security import get_secret



def user_agent() -> dict:
    """Wikimedia's User-Agent policy (https://w.wiki/4wJS) asks automated clients to include contact
    details. Set RESEARCH_CONTACT (a URL or email you choose) in backend/.env to comply."""
    import os

    contact = os.environ.get("RESEARCH_CONTACT", "").strip()
    return {"User-Agent": f"ViralMind/0.1 (self-hosted personal research tool{'; ' + contact if contact else ''})"}
SKIP_PREFIXES = ("Main_Page", "Special:", "Wikipedia:", "Portal:", "File:", "Help:", "Talk:", "Category:", "Template:", "User:")


def _wikipedia(client: httpx.Client) -> list[dict]:
    day = datetime.now(timezone.utc) - timedelta(days=1)
    for back in range(3):  # data for "yesterday" is sometimes published late
        d = day - timedelta(days=back)
        url = f"https://wikimedia.org/api/rest_v1/metrics/pageviews/top/en.wikipedia/all-access/{d:%Y/%m/%d}"
        r = client.get(url)
        if r.status_code == 200:
            arts = r.json()["items"][0]["articles"]
            out = []
            for a in arts:
                t = a["article"]
                if t.startswith(SKIP_PREFIXES) or t in ("-", "Cleopatra"):
                    continue
                out.append({"title": t.replace("_", " "), "url": f"https://en.wikipedia.org/wiki/{t}",
                            "metric_value": a["views"], "metric_label": f"Wikipedia views on {d:%Y-%m-%d}",
                            "category": "curiosity"})
                if len(out) >= 60:
                    break
            return out
    if r.status_code == 403:
        raise RuntimeError("Wikimedia refused the request (403). Per their User-Agent policy, set RESEARCH_CONTACT "
                           "(your URL or email) in backend/.env and restart.")
    raise RuntimeError(f"Wikimedia returned {r.status_code}")


def _hackernews(client: httpx.Client) -> list[dict]:
    ids = client.get("https://hacker-news.firebaseio.com/v0/topstories.json").json()[:40]
    out = []
    for i in ids:
        it = client.get(f"https://hacker-news.firebaseio.com/v0/item/{i}.json").json() or {}
        if it.get("type") != "story" or not it.get("title"):
            continue
        out.append({"title": it["title"], "url": it.get("url") or f"https://news.ycombinator.com/item?id={i}",
                    "metric_value": it.get("score"), "metric_label": "HN points",
                    "category": "science_tech", "raw": {"comments": it.get("descendants")}})
    return out


def _youtube(client: httpx.Client, key: str, region: str) -> list[dict]:
    out = []
    for cat in ("28", "27"):  # Science & Technology, Education
        r = client.get("https://www.googleapis.com/youtube/v3/videos", params={
            "part": "snippet,statistics", "chart": "mostPopular", "regionCode": region,
            "videoCategoryId": cat, "maxResults": 25, "key": key})
        if r.status_code != 200:
            continue
        for v in r.json().get("items", []):
            out.append({"title": v["snippet"]["title"], "url": f"https://youtube.com/watch?v={v['id']}",
                        "metric_value": float(v.get("statistics", {}).get("viewCount", 0) or 0),
                        "metric_label": "YouTube views (lifetime)", "category": "video_trend",
                        "raw": {"channel": v["snippet"]["channelTitle"], "category_id": cat}})
    if not out:
        raise RuntimeError("YouTube API returned no data (check key / quota)")
    return out


def _newsapi(client: httpx.Client, key: str) -> list[dict]:
    out = []
    for cat in ("science", "technology", "health"):
        r = client.get("https://newsapi.org/v2/top-headlines",
                       params={"category": cat, "language": "en", "pageSize": 15}, headers={"X-Api-Key": key})
        if r.status_code != 200:
            continue
        for a in r.json().get("articles", []):
            out.append({"title": a["title"], "url": a.get("url"), "metric_value": None,
                        "metric_label": "headline (no volume metric)", "category": f"news_{cat}",
                        "raw": {"source": (a.get("source") or {}).get("name")}})
    if not out:
        raise RuntimeError("NewsAPI returned no data (check key)")
    return out


def collect(db: Session, cycle_id: int | None = None) -> tuple[list[TrendSignal], list[dict]]:
    """Fetch from every available source. Returns (signals, per-source status report)."""
    from .app_settings import get_setting

    region = get_setting(db, "research").get("region", "US")
    statuses: list[dict] = []
    signals: list[TrendSignal] = []
    yt_key = get_secret(db, "YOUTUBE_API_KEY")
    news_key = get_secret(db, "NEWSAPI_KEY")
    sources = [
        ("wikipedia", lambda c: _wikipedia(c), True),
        ("hackernews", lambda c: _hackernews(c), True),
        ("youtube", lambda c: _youtube(c, yt_key, region), bool(yt_key)),
        ("newsapi", lambda c: _newsapi(c, news_key), bool(news_key)),
    ]
    with httpx.Client(timeout=20, headers=user_agent(), follow_redirects=True) as client:
        for name, fn, enabled in sources:
            if not enabled:
                statuses.append({"source": name, "status": "not_configured", "count": 0,
                                 "note": "Add the API key in Settings to enable this source."})
                continue
            try:
                items = fn(client)
                for it in items:
                    s = TrendSignal(cycle_id=cycle_id, source=name, title=it["title"][:300], url=it.get("url"),
                                    metric_value=it.get("metric_value"), metric_label=it.get("metric_label"),
                                    category=it.get("category"), raw=it.get("raw"), is_estimated=False)
                    db.add(s)
                    signals.append(s)
                statuses.append({"source": name, "status": "ok", "count": len(items)})
            except Exception as e:  # each source fails independently
                statuses.append({"source": name, "status": "error", "count": 0, "note": str(e)[:200]})
    statuses.append({"source": "tiktok_research", "status": "requires_approval" if not get_secret(db, "TIKTOK_RESEARCH_ACCESS") else "configured_unverified",
                     "count": 0, "note": "TikTok Research API access is granted by TikTok to approved researchers only. TikTok Creative Center trends must be reviewed manually."})
    db.commit()
    return signals, statuses
