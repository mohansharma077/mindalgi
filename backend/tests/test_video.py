"""Storyboard planner, motion graphics, AI video provider adapters (HTTP mocked), TikTok scopes, A/B analysis."""
import io

import pytest
from PIL import Image

from app.models import Idea, Script, TikTokAccount
from app.providers import video as vp
from app.services import analytics, media, storyboard, tiktok
from app.services.motion_graphics import render_graphic


def _script(db) -> Script:
    idea = Idea(title="Test idea", concept="c", hook="h", territory="t", status="approved")
    db.add(idea)
    db.flush()
    scenes = [
        {"purpose": "hook", "narration": "There's one face you will never see with your own eyes. Yours.", "on_screen_text": "NEVER SEEN"},
        {"purpose": "development", "narration": "A mirror shows it flipped. A phone up close uses a wide lens that can make your nose look bigger."},
        {"purpose": "interrupt", "narration": "In a 1977 study, people preferred their mirror image. Their friends preferred the real one."},
        {"purpose": "engagement", "narration": "Mirror you, or photo you. Which one looks right?", "on_screen_text": "MIRROR OR PHOTO?"},
    ]
    from app.services.scripts import normalise_scenes
    sc, total = normalise_scenes(scenes, "cinematic")
    s = Script(idea_id=idea.id, title="Test", scenes=sc, duration_s=int(total), visual_style="cinematic")
    db.add(s)
    db.commit()
    return s


def test_offline_storyboard_matches_narration(db):
    s = _script(db)
    sb = storyboard.ensure(db, s)
    shots = sb["shots"]
    assert {x["scene_index"] for x in shots} == {0, 1, 2, 3}
    for si in range(4):  # shares per scene sum to 1 and excerpts reproduce the narration
        grp = [x for x in shots if x["scene_index"] == si]
        assert abs(sum(x["share"] for x in grp) - 1) < 1e-3
        assert " ".join(x["narration_excerpt"] for x in grp) == s.scenes[si]["narration"]
    assert shots[0]["hero"] and shots[0]["method"] == "t2v"
    stat = [x for x in shots if x["graphic"] and x["graphic"]["type"] == "stat"]
    assert stat and stat[0]["graphic"]["value"] == "1977"
    assert shots[-1]["graphic"]["type"] == "split"
    for x in shots:
        if x["method"] != "motion_graphic":
            assert x["narration_excerpt"] in x["visual_prompt"] and "no logos" in x["visual_prompt"].lower()
    assert storyboard.ai_shots(sb, "free") == set()
    assert shots[0]["id"] in storyboard.ai_shots(sb, "hero")


def test_shot_edit_revalidates(db):
    s = _script(db)
    sb = storyboard.ensure(db, s)
    sid = sb["shots"][0]["id"]
    sb2 = storyboard.update_shot(db, s, sid, {"method": "motion_graphic", "graphic": {"type": "nope"}})
    g = sb2["shots"][0]["graphic"]
    assert sb2["shots"][0]["method"] == "motion_graphic" and g["type"] == "kinetic_text"  # invalid type repaired


def test_motion_graphic_renders(tmp_path):
    out = render_graphic({"type": "globe3d", "label": "Mere exposure"}, 0.5, 24, tmp_path / "g.mp4")
    assert out.exists() and out.stat().st_size > 1000


def test_free_mode_costs_nothing(db):
    s = _script(db)
    est = storyboard.estimate(db, s, storyboard.ensure(db, s), "full")
    assert est["total_usd"] == 0 and est["video_provider"] == "local"


def _png() -> bytes:
    b = io.BytesIO()
    Image.new("RGB", (64, 96), (10, 20, 30)).save(b, "PNG")
    return b.getvalue()


class _R:
    def __init__(self, code, data=None, content=b""):
        self.status_code, self._d, self.content, self.text = code, data, content, str(data)

    def json(self):
        return self._d


def test_runway_adapter_shapes(monkeypatch):
    calls = []

    def post(url, headers=None, json=None, timeout=None):
        calls.append(("POST", url, headers, json))
        return _R(200, {"id": "task-1"})

    def get(url, headers=None, timeout=None, follow_redirects=None):
        calls.append(("GET", url, headers, None))
        if url.endswith("/v1/tasks/task-1"):
            return _R(200, {"status": "SUCCEEDED", "output": ["https://cdn.example/clip.mp4"]})
        return _R(200, content=b"\0" * 5000)

    monkeypatch.setattr(vp.httpx, "post", post)
    monkeypatch.setattr(vp.httpx, "get", get)
    monkeypatch.setattr(vp.time, "sleep", lambda s: None)
    data = vp.runway_i2v(_png(), "slow push-in", "secret", duration=3.3)
    assert len(data) == 5000
    _, url, h, body = calls[0]
    assert url == "https://api.dev.runwayml.com/v1/image_to_video"
    assert h["Authorization"] == "Bearer secret" and h["X-Runway-Version"] == "2024-11-06"
    assert body["model"] == "gen4_turbo" and body["ratio"] == "720:1280" and body["duration"] == 4
    assert body["promptImage"].startswith("data:image/jpeg;base64,")


def test_runway_safety_failure_not_retryable(monkeypatch):
    monkeypatch.setattr(vp.httpx, "post", lambda *a, **k: _R(200, {"id": "t"}))
    monkeypatch.setattr(vp.httpx, "get", lambda *a, **k: _R(200, {"status": "FAILED", "failureCode": "SAFETY.INPUT.TEXT"}))
    monkeypatch.setattr(vp.time, "sleep", lambda s: None)
    with pytest.raises(vp.VideoProviderError) as e:
        vp.runway_t2v("x", "k", 5)
    assert e.value.retryable is False


def test_fal_adapter_shapes(monkeypatch):
    sent = {}

    def post(url, headers=None, json=None, timeout=None):
        sent.update(url=url, headers=headers, json=json)
        return _R(200, {"status_url": "https://queue.fal.run/s", "response_url": "https://queue.fal.run/r"})

    def get(url, headers=None, timeout=None, follow_redirects=None):
        if url.endswith("/s"):
            return _R(200, {"status": "COMPLETED"})
        if url.endswith("/r"):
            return _R(200, {"video": {"url": "https://cdn.example/v.mp4"}})
        return _R(200, content=b"\0" * 4000)

    monkeypatch.setattr(vp.httpx, "post", post)
    monkeypatch.setattr(vp.httpx, "get", get)
    monkeypatch.setattr(vp.time, "sleep", lambda s: None)
    assert len(vp.fal_t2v("a mirror in haze", "k", 4.2)) == 4000
    assert sent["url"].endswith("fal-ai/kling-video/v3/pro/text-to-video")
    assert sent["headers"]["Authorization"] == "Key k"
    assert sent["json"]["aspect_ratio"] == "9:16" and sent["json"]["duration"] == "5"


def test_plan_clip_uses_t2v_when_keyframe_is_placeholder(db, monkeypatch):
    monkeypatch.setenv("RUNWAYML_API_SECRET", "x")
    p = media.plan_clip(db, "i2v", has_real_keyframe=False, duration=3.2)
    assert p["provider"] == "runway" and p["mode"] == "t2v" and p["seconds"] == 4
    assert p["usd"] == pytest.approx(0.48)
    p2 = media.plan_clip(db, "i2v", has_real_keyframe=True, duration=3.2)
    assert p2["mode"] == "i2v" and p2["usd"] == pytest.approx(0.20)


def test_tiktok_capabilities_reflect_granted_scopes(db):
    acc = TikTokAccount(open_id="o1", scopes="user.info.basic,video.upload,video.list", access_token_enc="x")
    db.add(acc)
    db.commit()
    try:
        cap = tiktok.capabilities(db)
        assert cap["can_upload_draft"] and not cap["can_direct_post"] and cap["recommended_mode"] == "draft"
        with pytest.raises(tiktok.TikTokError):
            tiktok.upload_video(db, path="nope.mp4", caption="c", mode="direct")
    finally:
        db.delete(acc)
        db.commit()


def test_ab_tests_detect_winner():
    rows = [{"script_id": 1, "variant": "A", "views": 2000, "title": "T", "completion_rate": None},
            {"script_id": 1, "variant": "B", "views": 900, "title": "T", "completion_rate": None},
            {"script_id": 2, "variant": "A", "views": 50, "title": "U", "completion_rate": None}]
    t = analytics.ab_tests(rows)
    assert len(t) == 1 and t[0]["winner"] == "A" and t[0]["significant"]


@pytest.mark.skipif(not (__import__("app.config", fromlist=["DATA_DIR"]).DATA_DIR / "voices" / "en_US-joe-medium.onnx").exists(),
                    reason="Piper voice model not installed")
def test_piper_voice_is_licensed_and_speaks():
    from app.providers import voice
    assert voice.piper_voice_for("calm_narrator_m") == "en_US-joe-medium"
    assert voice.piper_voice_for("calm_narrator_f") is None  # no commercially-licensed female Piper voice registered
    data, ext, _, lic = voice.piper_tts("Testing one two.", "calm_narrator_m")
    assert ext == "wav" and len(data) > 10000 and "CC0" in lic


def test_direct_post_follows_tiktok_ux_rules(db, monkeypatch, tmp_path):
    """Direct Post: privacy must be chosen, interactions default off, creator settings win, disclosure is sent."""
    from fastapi import HTTPException

    from app.routers.distribution import check_direct_post

    with pytest.raises(HTTPException, match="no default"):
        check_direct_post("direct", None, False, False, False)
    with pytest.raises(HTTPException, match="yourself, a third party, or both"):
        check_direct_post("direct", "PUBLIC_TO_EVERYONE", True, False, False)
    with pytest.raises(HTTPException, match="cannot be set to private"):
        check_direct_post("direct", "SELF_ONLY", True, False, True)
    check_direct_post("draft", None, False, False, False)  # rules only apply to Direct Post

    acc = TikTokAccount(open_id="o2", scopes="video.publish", access_token_enc="x")
    db.add(acc)
    db.commit()
    sent = {}
    info = {"creator_nickname": "Tess", "privacy_level_options": ["PUBLIC_TO_EVERYONE", "SELF_ONLY"],
            "comment_disabled": True, "duet_disabled": False, "stitch_disabled": False, "max_video_post_duration_sec": 60}
    monkeypatch.setattr(tiktok, "creator_info", lambda db, acc: info)

    def call(db, acc, method, path, json=None):
        sent["body"] = json
        return {"upload_url": "https://upload.example/x", "publish_id": "p1"}

    monkeypatch.setattr(tiktok, "_call", call)
    monkeypatch.setattr(tiktok.httpx, "put", lambda *a, **k: _R(201))
    f = tmp_path / "v.mp4"
    f.write_bytes(b"0" * 1000)
    try:
        tiktok.upload_video(db, path=str(f), caption="c", mode="direct", privacy_level="PUBLIC_TO_EVERYONE",
                            disable_comment=False, disable_duet=False, disable_stitch=True,
                            brand_organic=True, brand_content=False, duration_s=30)
        pi = sent["body"]["post_info"]
        assert pi["disable_comment"] is True  # creator turned comments off in TikTok: stays off
        assert pi["disable_duet"] is False and pi["disable_stitch"] is True
        assert pi["brand_organic_toggle"] is True and pi["brand_content_toggle"] is False
        with pytest.raises(tiktok.TikTokError, match="up to 60s"):
            tiktok.upload_video(db, path=str(f), caption="c", mode="direct", privacy_level="SELF_ONLY", duration_s=90)
        with pytest.raises(tiktok.TikTokError, match="cannot be set to private"):
            tiktok.upload_video(db, path=str(f), caption="c", mode="direct", privacy_level="SELF_ONLY", brand_content=True)
    finally:
        db.delete(acc)
        db.commit()
