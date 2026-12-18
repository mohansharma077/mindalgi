"""Series: schedule maths, validation, the episode pipeline (AI calls faked) and the new caption styles."""
from __future__ import annotations

from datetime import datetime

import pytest

from app.modules.series import catalog, service
from app.modules.series.models import Series
from app.services import llm, render
from test_billing import signup, subscribe

GOOD = {"name": "Myths nightly", "niche": "myths", "art_style": "epic_myth", "caption_style": "bold_outline",
        "voice_style": "mystery_m", "music_moods": ["epic"], "length": "short", "post_time": "18:00",
        "timezone": "Europe/London", "days": [0, 2, 4]}


def test_next_post_time_respects_days_time_zone_and_lead():
    s = Series(post_time="18:00", timezone="Europe/London", days=[0, 2, 4], active=True)  # Mon, Wed, Fri
    # Tue 15 Dec 2026 12:00 UTC -> next is Wed 16 Dec 18:00 London (= 18:00 UTC in winter)
    assert service.next_post_time(s, datetime(2026, 12, 15, 12, 0)) == datetime(2026, 12, 16, 18, 0)
    # starts 6 h before; if it's already too late to prepare Wednesday's, plan Friday's
    service.plan_next(s, datetime(2026, 12, 15, 12, 0))
    assert s.next_run_at == datetime(2026, 12, 16, 12, 0)
    service.plan_next(s, datetime(2026, 12, 16, 13, 0))
    assert s.next_run_at == datetime(2026, 12, 18, 12, 0)
    summer = Series(post_time="18:00", timezone="Europe/London", days=[0, 1, 2, 3, 4, 5, 6], active=True)
    assert service.next_post_time(summer, datetime(2027, 7, 1, 0, 0)) == datetime(2027, 7, 1, 17, 0)  # BST
    s.active = False
    service.plan_next(s)
    assert s.next_run_at is None


def test_create_validates_choices_and_never_shows_made_up_numbers(client):
    c = signup("series.make@example.test")
    cat = c.get("/api/series/catalog").json()
    assert {n["key"] for n in cat["niches"]} == set(catalog.NICHES)
    flat = str(cat).lower()
    assert "views" not in flat and "trending" not in flat and "creators" not in flat
    for bad in ({"art_style": "nope"}, {"caption_style": "nope"}, {"voice_style": "nope"}, {"post_time": "25:00"},
                {"days": []}, {"timezone": "Mars/Base"}, {"niche": "custom", "niche_custom": "short"},
                {"music_moods": ["disco"]}):
        assert c.post("/api/series", json={**GOOD, **bad}).status_code == 400, bad
    r = c.post("/api/series", json={**GOOD, "motion_hook": True})
    assert r.status_code == 403 and r.json()["detail"]["plan_limit"]  # Free plan: no AI video first scene
    s = c.post("/api/series", json=GOOD).json()
    assert s["next_post_at"] and s["next_run_at"] and s["days"] == [0, 2, 4] and s["episodes"] == []
    s2 = c.patch(f"/api/series/{s['id']}", json={"active": False}).json()
    assert s2["next_run_at"] is None and s2["next_post_at"] is None
    own = c.post("/api/series", json={**GOOD, "niche": "custom", "niche_custom": "Forgotten inventors of the 1800s"})
    assert own.status_code == 200 and own.json()["niche_name"] == "Your own topic"
    other = signup("series.other@example.test")
    assert other.get(f"/api/series/{s['id']}").status_code == 404
    assert c.delete(f"/api/series/{s['id']}").json() == {"ok": True}


def test_episode_is_written_rendered_and_left_for_review(client, db, monkeypatch):
    from app import tenancy
    from app.models import Notification, Publication, Video
    from app.services import costs

    c = signup("series.episode@example.test")
    from test_billing import ws_of
    ws = ws_of(c)
    tenancy.scope(db, ws)
    s = Series(**{**GOOD, "name": "Test myths"}, episodes=[{"title": "Perseus and Medusa"}])
    db.add(s)
    db.commit()
    seen = {}

    class Res:
        data = {"title": "Orpheus looks back", "concept": "A love story", "hook": "He had one rule.",
                "storyline": "He went down. He sang. He looked back.", "payoff": "He lost her.",
                "comment_question": "Would you have looked?"}
        model = "fake"

    def fake_complete(db, **kw):
        seen["topic_prompt"] = kw["prompt"]
        return Res()
    monkeypatch.setattr(llm, "complete_json", fake_complete)
    monkeypatch.setattr(service.llm, "complete_json", fake_complete)

    def fake_render(db, video, **kw):
        seen["render"] = kw
        video.status, video.path = "rendered", "videos/fake.mp4"
        db.commit()
        return video
    monkeypatch.setattr(service.render_svc, "render_video", fake_render)
    out = service.run_job(db, "series_episode", {"series_id": s.id, "planned_for": "2026-12-16T18:00:00"}, lambda m: None)
    db.refresh(s)
    assert "Perseus and Medusa" in seen["topic_prompt"]  # earlier episodes are excluded
    kw = seen["render"]
    assert kw["caption_style"] == "bold_outline" and kw["music_mood"] == "epic" and kw["voice_style"] == "mystery_m"
    ep = s.episodes[-1]
    assert ep["status"] == "ready" and ep["title"] == "Orpheus looks back" and ep["video_id"] == out["video_id"]
    assert s.episode_count == 1
    assert db.get(Video, out["video_id"]).status == "rendered"
    assert db.query(Publication).filter_by(video_id=out["video_id"]).count() == 0  # never queued to post by itself
    assert db.query(Notification).filter(Notification.title.like("%ready to review%")).count() >= 1

    def broken(db, **kw):
        raise costs.BudgetExceeded("Daily platform budget reached", 0.05, 0.0)
    monkeypatch.setattr(service.llm, "complete_json", broken)
    with pytest.raises(costs.BudgetExceeded):
        service.run_job(db, "series_episode", {"series_id": s.id}, lambda m: None)
    db.refresh(s)
    assert s.episodes[-1]["status"] == "failed" and s.last_error.startswith("Paused for now")
    tenancy.scope(db, None)


def test_caption_styles_change_the_subtitles():
    words = [[{"word": "the", "start": 0.0, "end": 0.3}, {"word": "gods", "start": 0.3, "end": 0.7},
              {"word": "watched.", "start": 0.7, "end": 1.2}]]
    scenes = [{"start": 0.0, "duration": 1.3, "purpose": "development", "on_screen_text": ""}]
    base = render.build_ass(words, scenes, render.EDIT_STYLES["cinematic"])
    assert "THE" in base
    clean = render.build_ass(words, scenes, render.EDIT_STYLES["cinematic"], cap=catalog.CAPTION_STYLES["clean"])
    assert "Bahnschrift" in clean and "the gods watched." in clean and "\\fad(80,0)" in clean  # one line, not per word
    kar = render.build_ass(words, scenes, render.EDIT_STYLES["cinematic"], cap=catalog.CAPTION_STYLES["karaoke"])
    assert "\\bord16" in kar and kar.count("Dialogue: 0") == 3
    head = render.build_ass(words, scenes, render.EDIT_STYLES["cinematic"], cap=catalog.CAPTION_STYLES["headline"])
    assert head.count("Dialogue: 0") == 3 and "\\fscx125" in head  # one word at a time
    for key in catalog.CAPTION_STYLES:  # every style renders
        assert "Style: Cap," in render.build_ass(words, scenes, render.EDIT_STYLES["cinematic"], cap=catalog.CAPTION_STYLES[key])


def test_music_moods_all_generate():
    from app.providers import audio_synth

    for mood in catalog.MUSIC_MOODS:
        x = audio_synth.ambient_bed(2.0, mood=mood, seed=3)
        assert len(x) == 96000 and float(abs(x).max()) > 0.1


def test_music_preview_is_generated_audio(client):
    c = signup("series.music@example.test")
    r = c.get("/api/series/music-preview/epic")
    assert r.status_code == 200 and r.headers["content-type"] == "audio/wav" and r.content[:4] == b"RIFF"
    assert c.get("/api/series/music-preview/disco").status_code == 404
    est = c.post("/api/series/estimate", json={"length": "long"}).json()
    assert est["credits"] > 0 and "placeholder_images" in est
