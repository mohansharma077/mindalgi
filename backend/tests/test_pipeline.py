"""End-to-end: research (offline bank) -> idea -> script -> render (real FFmpeg) -> publication approval flow."""
from app import worker
from app.models import Video


def test_full_pipeline(client, db):
    r = client.post("/api/research/run", json={"n": 8})
    assert r.status_code == 200
    worker.process_jobs(db)
    job = client.get(f"/api/jobs/{r.json()['job_id']}").json()
    assert job["status"] == "done", job
    ideas = client.get("/api/ideas").json()["items"]
    assert len(ideas) >= 8
    assert all("editorial estimate" in (i["score_notes"] or {}).get("all", "") for i in ideas)
    cycle = client.get("/api/research/cycles").json()[0]
    assert any(s["source"] == "tiktok_research" and s["status"] == "requires_approval" for s in cycle["sources"])

    idea = ideas[0]
    s = client.post(f"/api/ideas/{idea['id']}/scripts", json={}).json()
    assert s["scenes"] and s["duration_s"] >= 10
    assert s["scenes"][0]["purpose"] == "hook"
    assert client.get(f"/api/scripts/{s['id']}/render-estimate").json()["total_usd"] == 0.0

    # shorten the script for a quick test render
    scenes = s["scenes"][:2] + s["scenes"][-1:]
    client.patch(f"/api/scripts/{s['id']}", json={"scenes": scenes})
    r = client.post(f"/api/scripts/{s['id']}/render", json={"edit_styles": ["minimal"], "fps": 24})
    assert r.status_code == 200, r.text
    vid = r.json()["video_ids"][0]
    worker.process_jobs(db)
    v = client.get(f"/api/videos/{vid}").json()
    assert v["status"] == "rendered", v.get("render_log")
    assert v["validation"]["ok"] and v["validation"]["checks"]["resolution_1080x1920"]
    assert v["uses_placeholder_media"] is True
    assert client.get(v["url"]).status_code == 200

    # publication requires approval; approval without TikTok connection is refused for non-manual modes
    p = client.post("/api/publications", json={"video_id": vid, "caption": "test", "hashtags": ["#science"], "mode": "draft"}).json()
    assert p["status"] == "awaiting_approval"
    assert client.post(f"/api/publications/{p['id']}/approve").status_code == 400
    # duplicate prevention
    dup = client.post("/api/publications", json={"video_id": vid, "caption": "again"})
    assert dup.status_code == 400 and "Duplicate" in dup.json()["detail"]
    client.post(f"/api/publications/{p['id']}/cancel")
    # manual workflow
    m = client.post("/api/publications", json={"video_id": vid, "caption": "manual", "mode": "manual"}).json()
    assert client.post(f"/api/publications/{m['id']}/approve").json()["status"] == "manual_pending"
    done = client.post(f"/api/publications/{m['id']}/manual-published",
                       json={"share_url": "https://www.tiktok.com/@me/video/7300000000000000000"}).json()
    assert done["status"] == "published" and done["tiktok_video_id"] == "7300000000000000000"

    # analytics: manual entry, no invented metrics
    s0 = client.get("/api/analytics/summary").json()
    assert s0["published_count"] == 1 and s0["with_metrics"] == 0
    client.post(f"/api/analytics/manual/{m['id']}", json={"views": 1200, "likes": 90, "completion_rate": 0.2})
    s1 = client.get("/api/analytics/summary").json()
    assert s1["total_views"] == 1200 and s1["poor_retention"]
    assert client.post("/api/strategy/refresh", json={}).json()["status"] == "insufficient_data"
    assert client.get("/api/overview").status_code == 200
    assert db.query(Video).count() >= 1


def test_comments(client):
    client.post("/api/comments/import", json={"text": "amy: how does this work?\nbob: follow me for free followers http://x.y\ncat: you should do part 2 on dreams"})
    c = client.get("/api/comments").json()
    cats = {x["text"][:8]: x["category"] for x in c["items"]}
    assert "spam" in cats.values() and "question" in cats.values() and "suggestion" in cats.values()
    assert client.post("/api/comments/analyse", json={}).json()["status"] == "ok"
