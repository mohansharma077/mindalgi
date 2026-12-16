from datetime import timedelta

from app.models import Credential, utcnow
from app.services import costs, ideas, tiktok
from app.services.render import estimate_word_times, build_ass


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json()["ok"] is True
    assert r.json()["ai"] is False  # no key in tests


def test_credentials_are_encrypted_and_never_returned(client, db):
    r = client.put("/api/credentials/NEWSAPI_KEY", json={"value": "secret-value-1234"})
    assert r.status_code == 200
    listing = client.get("/api/credentials").json()
    item = next(c for c in listing if c["name"] == "NEWSAPI_KEY")
    assert item["configured"] and item["hint"].endswith("1234") and "•" in item["hint"]  # masked
    assert "secret-value-1234" not in str(listing)
    row = db.query(Credential).filter_by(name="NEWSAPI_KEY").one()
    assert "secret-value" not in row.encrypted_value
    assert client.delete("/api/credentials/NEWSAPI_KEY").json()["deleted"] is True
    assert client.put("/api/credentials/NOT_A_KEY", json={"value": "abcdefgh"}).status_code == 404


def test_opportunity_score_inverts_competition():
    base = {d: 5 for d in ideas.SCORE_DIMENSIONS}
    low = ideas.opportunity_score({**base, "competition": 1})
    high = ideas.opportunity_score({**base, "competition": 9})
    assert low > high
    assert ideas.opportunity_score({d: 10 for d in ideas.SCORE_DIMENSIONS} | {"competition": 0}) == 100.0


def test_duplicate_detection():
    existing = [("You Have Never Seen Your Own Face", "mirror reversed reflections")]
    assert ideas.is_duplicate("You've never seen your own face", "mirror reflections", existing)
    assert not ideas.is_duplicate("Octopus arms that think", "neurons in arms", existing)


def test_budget_guard(db):
    from app.services.app_settings import update_setting
    update_setting(db, "budget", {"daily_limit_usd": 1.0, "require_confirmation_above_usd": 0.25})
    costs.guard(db, 0.10, "small call")  # fine
    try:
        costs.guard(db, 0.50, "medium call")
        raise AssertionError("expected confirmation")
    except costs.ConfirmationRequired:
        pass
    costs.guard(db, 0.50, "medium call", confirmed=True)
    try:
        costs.guard(db, 5.0, "huge", confirmed=True)
        raise AssertionError("expected budget exceeded")
    except costs.BudgetExceeded:
        pass
    costs.record(db, provider="test", operation="x", cost_usd=0.95)
    try:
        costs.guard(db, 0.10, "after spend", confirmed=True)
        raise AssertionError("expected budget exceeded after spend")
    except costs.BudgetExceeded:
        pass
    costs.record(db, provider="test", operation="x", cost_usd=-0.95)  # restore for other tests


def test_tiktok_chunk_plan():
    MB = 1024 * 1024
    assert tiktok.chunks_for(3 * MB) == 1
    assert tiktok._chunk_plan(13_661_411) == (13_661_411, 1)  # one piece: chunk_size must equal the file size
    assert tiktok._chunk_plan(64 * MB) == (64 * MB, 1)
    assert tiktok._chunk_plan(100 * MB) == (10 * MB, 10)  # 10MB chunks, remainder in the last chunk


def test_tiktok_connect_requires_config(client):
    r = client.post("/api/tiktok/connect")
    assert r.status_code == 400 and "TIKTOK_CLIENT_KEY" in r.json()["detail"]


def test_oauth_state_rejected(client):
    r = client.get("/api/tiktok/callback?code=abc&state=forged", follow_redirects=False)
    assert r.status_code in (302, 307) and "error=bad_state" in r.headers["location"]


def test_auto_publish_requires_ack(client):
    r = client.put("/api/settings/publishing", json={"value": {"auto_publish_enabled": True}})
    # Free doesn't include auto-publishing (403); on plans that do, it still needs acknowledgement (400,
    # covered in test_permissions). Either way nothing changes.
    assert r.status_code in (400, 403)
    r = client.get("/api/settings").json()
    assert r["settings"]["publishing"]["auto_publish_enabled"] is False
    assert r["settings"]["publishing"]["require_approval"] is True


def test_captions():
    words = estimate_word_times("Hello there, curious mind.", 1.0, 2.0)
    assert words[0]["start"] == 1.0 and abs(words[-1]["end"] - 3.0) < 1e-6
    ass = build_ass([words], [{"start": 1.0, "duration": 2.5, "purpose": "hook", "on_screen_text": "HOOK"}],
                    {"caption_font": "Arial", "caption_size": 70, "accent": "&H00C6E000"})
    assert "Dialogue:" in ass and "CURIOUS" in ass


def test_offline_mode_switch_overrides_saved_key(client):
    client.put("/api/credentials/ANTHROPIC_API_KEY", json={"value": "sk-ant-test-not-real"})
    try:
        assert client.get("/api/health").json()["ai"] is True
        client.put("/api/settings/models", json={"value": {"ai_enabled": False}})
        h = client.get("/api/health").json()
        assert h["ai"] is False and h["ai_key_saved"] is True
        est = client.get("/api/research/estimate").json()
        assert est["usd"] == 0.0 and "switched off" in est["note"]
    finally:
        client.put("/api/settings/models", json={"value": {"ai_enabled": True}})
        client.delete("/api/credentials/ANTHROPIC_API_KEY")


def test_tiktok_errors_creators_can_act_on_are_plain(monkeypatch):
    import httpx
    import pytest
    from app.services import tiktok

    class R:
        status_code = 403
        def json(self):
            return {"error": {"code": "unaudited_client_can_only_post_to_private_accounts", "message": "x"}}

    monkeypatch.setattr(tiktok, "access_token", lambda db, acc: "t")
    monkeypatch.setattr(httpx, "request", lambda *a, **k: R())
    with pytest.raises(tiktok.TikTokError) as e:
        tiktok._call(None, None, "POST", "/x")
    assert "Private account" in str(e.value) and "Only me" in str(e.value) and e.value.code == "unaudited_client_can_only_post_to_private_accounts"


def test_tiktok_review_status_is_set_by_an_admin_not_guessed(client):
    assert client.get("/api/tiktok/status").json()["review_pending"] is True  # default until TikTok approves
    assert client.get("/api/tiktok/capabilities").json()["review_pending"] is True
    try:
        assert client.put("/api/settings/tiktok_platform", json={"value": {"app_reviewed": True}}).status_code == 200
        assert client.get("/api/tiktok/status").json()["review_pending"] is False
    finally:
        client.put("/api/settings/tiktok_platform", json={"value": {"app_reviewed": False}})


def test_pricing_marks_unconfigured_ai_as_unavailable_without_exposing_keys(client):
    from fastapi.testclient import TestClient
    from app.main import app

    with TestClient(app) as anon:  # the pricing page is public
        d = anon.get("/api/billing/plans").json()
    av = d["available"]
    assert set(av) >= {"ai_writing", "ai_video", "ai_images", "ai_voice", "premium_voice", "premium_video", "providers"}
    assert all(isinstance(v, bool) for k, v in av.items() if k != "providers")
    rows = {e["action"]: e["available"] for e in d["estimates"]}
    assert rows["Analyse 1 minute of long-form video"] is True and rows["Local Piper voice"] is True  # run on our server
    if "runway" not in av["providers"]:
        assert rows["5 s image-to-video, Runway Gen-4 Turbo"] is False
    assert "sk-" not in str(d) and "KEY" not in str(av)


def test_overview_reports_videos_made_for_the_start_here_card(client):
    assert isinstance(client.get("/api/overview").json()["videos_made"], int)
