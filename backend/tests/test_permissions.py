"""Roles, plan permissions and limits: enforced on the server, not just hidden in the UI."""
from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

import app.models as models
from app import tenancy
from app.db import SessionLocal
from app.models import AuditLog, Idea, User, Video
from app.services import accounts, costs, credits, permissions

from test_billing import long_sessions, signup, status, sub_id, subscribe, travel, ws_of  # noqa: F401

PW = "a-long-password-123"


def _app():
    from app.main import app

    return app


def perms(c: TestClient) -> dict:
    return c.get("/api/permissions").json()


def me_id(c: TestClient) -> int:
    return c.get("/api/auth/me").json()["user"]["id"]


@pytest.fixture()
def free_plan_restore(client):
    """Tests that tighten the Free plan put it back afterwards."""
    before = client.get("/api/admin/plans").json()["plans"][0]
    yield
    r = client.put("/api/admin/plans/free", json={"values": {"entitlements": before["entitlements"],
                                                              "limits": before["limits"]}})
    assert r.status_code == 200, r.text


# ---------------------------------------------------------------- roles
def test_public_signup_is_always_a_user_and_cannot_self_promote(client):
    from conftest import verified_signup

    c = TestClient(_app())
    r = verified_signup(c, "sneaky@example.test", PW, role="ADMIN", is_admin=True)  # extra fields are ignored
    assert r.json()["role"] == "USER" and r.json()["redirect"] == "/"
    me = c.get("/api/auth/me").json()["user"]
    assert me["role"] == "USER"
    assert c.patch(f"/api/admin/users/{me['id']}", json={"role": "ADMIN"}).status_code == 403
    assert perms(c)["role"] == "USER" and perms(c)["platform_permissions"] == []
    db = SessionLocal()
    assert db.get(User, me["id"]).role == "USER"
    db.close()


ADMIN_GETS = ["/api/admin/overview", "/api/admin/plans", "/api/admin/users", "/api/admin/payments", "/api/admin/usage",
              "/api/admin/events", "/api/admin/activity", "/api/admin/permissions", "/api/credentials"]


def test_users_are_kept_out_of_every_admin_route(client):
    c = signup("nosy@example.test")
    for path in ADMIN_GETS:
        assert c.get(path).status_code == 403, path
    for method, path, body in [("post", "/api/admin/stripe/sync", None), ("put", "/api/admin/plans/free", {"values": {}}),
                               ("post", "/api/admin/users", {"email": "x@example.test"}),
                               ("post", "/api/admin/workspaces/1/credits", {"delta": 100, "reason": "free money"}),
                               ("put", "/api/admin/config", {"billing": {"credits_per_usd": 1}}),
                               ("delete", "/api/admin/users/1", None),
                               ("put", "/api/settings/platform_budget", {"value": {"daily_limit_usd": 9999}}),
                               ("put", "/api/settings/tiktok_platform", {"value": {"app_reviewed": True}}),
                               ("put", "/api/credentials/STRIPE_SECRET_KEY", {"value": "sk_test_123456"})]:
        r = getattr(c, method)(path, **({"json": body} if body is not None else {}))
        assert r.status_code == 403, (method, path, r.status_code)
    assert TestClient(_app()).get("/api/admin/overview").status_code == 401  # signed out
    assert "billing" not in c.get("/api/settings").json()["settings"]  # platform settings hidden from users
    assert "billing" in client.get("/api/settings").json()["settings"]


def test_admin_manages_users_roles_and_is_audited(client):
    admin_id = me_id(client)
    r = client.post("/api/admin/users", json={"email": "made.by.admin@example.test", "name": "Made", "mark_verified": True})
    assert r.status_code == 201 and r.json()["role"] == "USER"
    uid, temp = r.json()["id"], r.json()["temporary_password"]
    u = TestClient(_app())
    assert u.post("/api/auth/login", json={"email": "made.by.admin@example.test", "password": temp}).status_code == 200
    assert u.get("/api/auth/me").json()["billing"]["plan"] == "free"  # own workspace, default plan
    # edit + suspend (signed out immediately) + activate
    assert client.patch(f"/api/admin/users/{uid}", json={"name": "Renamed"}).status_code == 200
    assert client.patch(f"/api/admin/users/{uid}", json={"is_active": False}).status_code == 200
    assert u.get("/api/auth/me").status_code == 401
    assert TestClient(_app()).post("/api/auth/login", json={"email": "made.by.admin@example.test",
                                                            "password": temp}).status_code == 403
    assert client.patch(f"/api/admin/users/{uid}", json={"is_active": True}).status_code == 200
    # roles: promote, then the admin can't remove their own role or the last admin
    assert client.patch(f"/api/admin/users/{uid}", json={"role": "ADMIN"}).status_code == 200
    assert client.patch(f"/api/admin/users/{admin_id}", json={"role": "USER"}).status_code == 400
    assert client.patch(f"/api/admin/users/{uid}", json={"role": "USER"}).status_code == 200
    db = SessionLocal()
    with pytest.raises(accounts.AuthError):  # demoting the only admin is refused (CLI path too)
        accounts.set_platform_role(db, db.get(User, admin_id), "USER", actor="test")
    db.close()
    # delete: anonymised, can't sign in, workspace suspended
    r = client.delete(f"/api/admin/users/{uid}")
    assert r.status_code == 200 and r.json()["suspended_workspaces"]
    assert TestClient(_app()).post("/api/auth/login", json={"email": "made.by.admin@example.test",
                                                            "password": temp}).status_code == 404  # gone
    assert client.delete(f"/api/admin/users/{admin_id}").status_code == 400
    log = client.get(f"/api/admin/activity?admin_only=true").json()
    actions = {(e["action"], e["actor"]) for e in log}
    for a in ("admin.user_create", "admin.user_update", "admin.role_change", "admin.user_delete"):
        assert (a, f"admin:{admin_id}") in actions, a


def test_admin_adds_and_removes_credits(client):
    c = signup("credits.adjust@example.test")
    ws = ws_of(c)
    assert client.post(f"/api/admin/workspaces/{ws}/credits", json={"delta": 200, "reason": "support"}).json()["balance"] == 300
    assert client.post(f"/api/admin/workspaces/{ws}/credits", json={"delta": -100, "reason": "abuse"}).json()["balance"] == 200
    assert client.post(f"/api/admin/workspaces/{ws}/credits", json={"delta": -999, "reason": "too much"}).status_code == 400
    assert client.post(f"/api/admin/workspaces/{ws}/credits", json={"delta": 5, "reason": ""}).status_code == 400
    kinds = [e["kind"] for e in c.get("/api/billing/wallet").json()["ledger"]]
    assert "admin_grant" in kinds and "admin_deduct" in kinds


def test_plan_features_and_limits_are_validated(client):
    assert client.put("/api/admin/plans/free", json={"values": {"entitlements": ["ideas", "teleport"]}}).status_code == 400
    assert client.put("/api/admin/plans/free", json={"values": {"limits": {"storage_mb": -1}}}).status_code == 400
    assert client.put("/api/admin/plans/free", json={"values": {"limits": {"renders_per_month": 1e12}}}).status_code == 400
    assert client.put("/api/admin/plans/free", json={"values": {"limits": {"made_up": 3}}}).status_code == 400


# ---------------------------------------------------------------- isolation
def test_users_cannot_reach_other_workspaces(client):
    a, b = signup("owner.a@example.test"), signup("owner.b@example.test")
    db = SessionLocal()
    tenancy.scope(db, ws_of(a))
    idea = Idea(title="A only")
    vid = Video(edit_style="clean", status="rendered", path="videos/a-only.mp4")
    db.add_all([idea, vid])
    db.commit()
    iid, vid_id = idea.id, vid.id
    db.close()
    assert b.get(f"/api/ideas/{iid}").status_code == 404
    assert b.patch(f"/api/ideas/{iid}", json={"title": "mine now"}).status_code == 404
    assert b.get(f"/api/videos/{vid_id}").status_code == 404
    assert b.delete(f"/api/videos/{vid_id}").status_code == 404
    assert b.get("/api/media/videos/a-only.mp4").status_code in (403, 404)
    assert b.post("/api/auth/workspace", json={"workspace_id": ws_of(a)}).status_code == 403
    assert a.get(f"/api/ideas/{iid}").status_code == 200


# ---------------------------------------------------------------- plan restrictions can't be bypassed
def test_feature_switched_off_blocks_the_api(client, free_plan_restore):
    c = signup("no.clipping@example.test")
    feats = [f for f in client.get("/api/admin/plans").json()["plans"][0]["entitlements"] if f != "clipping"]
    assert client.put("/api/admin/plans/free", json={"values": {"entitlements": feats}}).status_code == 200
    assert perms(c)["features"]["clipping"]["enabled"] is False
    r = c.post("/api/clipping/projects/link", json={"url": "https://example.com/v.mp4", "rights_confirmed": True})
    assert r.status_code == 403 and r.json()["detail"]["plan_limit"]
    assert c.get("/api/clipping/projects").status_code == 200  # existing work stays readable


def test_storage_and_publishing_limits(client, free_plan_restore):
    c = signup("limits.two@example.test")
    ws = ws_of(c)
    assert client.put("/api/admin/plans/free", json={"values": {"limits": {"storage_mb": 0, "publishes_per_day": 0}}}).status_code == 200
    r = c.post("/api/assets/upload", data={"kind": "image", "license": "my own photo"},
               files={"file": ("x.png", b"\x89PNG" + b"0" * 2048, "image/png")})
    assert r.status_code == 403 and "storage" in r.json()["detail"]["message"].lower()
    db = SessionLocal()
    tenancy.scope(db, ws)
    v = Video(edit_style="clean", status="rendered")
    db.add(v)
    db.commit()
    vid = v.id
    db.close()
    r = c.post("/api/publications", json={"video_id": vid, "caption": "hi"})
    assert r.status_code == 403 and "posts" in r.json()["detail"]["message"]


def test_daily_credit_cap_and_premium_models(client):
    c = signup("daily.cap@example.test")
    ws = ws_of(c)
    client.post(f"/api/admin/workspaces/{ws}/credits", json={"delta": 500, "reason": "test"})
    db = SessionLocal()
    tenancy.scope(db, ws)
    credits.charge(db, 40, "llm", "script", None, None)
    with pytest.raises(costs.PlanLimit):  # Free: 50 credits a day, even with 510 in the wallet
        credits.charge(db, 20, "llm", "another script", None, None)
    with pytest.raises(costs.PlanLimit):
        costs.guard(db, 0.2, "ideas", price_key="claude-sonnet-5-5", confirmed=True)  # 50 credits > 10 left today
    with pytest.raises(costs.PlanLimit):
        costs.guard(db, 0.01, "voice", price_key="elevenlabs:tts", confirmed=True)  # premium on Free
    db.close()
    travel(1)
    try:
        db = SessionLocal()
        tenancy.scope(db, ws)
        credits.charge(db, 45, "llm", "tomorrow's script", None, None)  # the daily window reset
        db.close()
    finally:
        travel(-1)


# ---------------------------------------------------------------- upgrades and expiry change permissions
def test_upgrade_grants_and_expiry_removes_features(client, fake):
    c = signup("lifecycle.perms@example.test")
    p = perms(c)
    assert not p["features"]["auto_publish"]["enabled"] and not p["features"]["premium_models"]["enabled"]
    assert p["limits"]["daily_credits"]["limit"] == 50
    r = c.put("/api/settings/publishing", json={"value": {"auto_publish_enabled": True, "acknowledge_auto_publish": True,
                                                          "require_approval": False}})
    assert r.status_code == 403
    subscribe(c, fake, "creator_pro")
    p = perms(c)
    assert p["plan"]["code"] == "creator_pro" and p["features"]["auto_publish"]["enabled"]
    assert p["features"]["premium_models"]["enabled"] and p["limits"]["daily_credits"]["limit"] == 1000
    r = c.put("/api/settings/publishing", json={"value": {"auto_publish_enabled": True, "acknowledge_auto_publish": True,
                                                          "require_approval": False}})
    assert r.status_code == 200
    travel(31)
    try:
        fake.renew(sub_id(c), paid=False)  # payment fails: grace keeps the plan for 7 days
        assert perms(c)["plan"]["code"] == "creator_pro"
        travel(8)  # grace over: Free permissions even though Stripe hasn't cancelled yet
        p = perms(c)
        assert p["plan"]["code"] == "free" and not p["features"]["auto_publish"]["enabled"]
        db = SessionLocal()
        tenancy.scope(db, ws_of(c))
        from app.services import media

        f = media.media_root() / "videos" / "perm-test.mp4"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"not really a video, only fingerprinted")
        v = Video(edit_style="clean", status="rendered", validation={"ok": True}, path="videos/perm-test.mp4")
        db.add(v)
        db.commit()
        from app.services import publishing

        pub = publishing.create(db, v, caption="after expiry", hashtags=[], scheduled_at=None)
        assert pub.status == "awaiting_approval"  # auto-publish stopped with the plan
        db.close()
        fake.retry_payment(sub_id(c), paid=False)  # Stripe cancels
        assert perms(c)["plan"]["code"] == "free" and status(c)["status"] == "canceled"
    finally:
        models._clock_offset = timedelta(0)


def test_cli_creates_and_demotes_admins(client, monkeypatch, capsys):
    from app import manage

    monkeypatch.setenv("VIRALMIND_ADMIN_PASSWORD", "cli-admin-password-1")
    assert manage.main(["create-admin", "--email", "cli.admin@example.test", "--name", "CLI"]) == 0
    db = SessionLocal()
    u = db.query(User).filter_by(email="cli.admin@example.test").one()
    assert u.role == "ADMIN" and u.password_hash.startswith("scrypt$")
    assert db.query(AuditLog).filter(AuditLog.action == "admin.role_change", AuditLog.actor == "cli",
                                     AuditLog.entity_id == str(u.id)).count() == 1
    db.close()
    assert manage.main(["demote", "--email", "cli.admin@example.test"]) == 0
    assert manage.main(["create-admin", "--email", "cli.admin@example.test"]) == 1  # already exists
