"""Registration: success, validation, duplicates, atomicity (no half-made accounts) and error responses."""
from __future__ import annotations

import threading

import pytest
from fastapi.testclient import TestClient

from app.db import SessionLocal
from app.models import AuditLog, CreditLot, Membership, Subscription, User, Workspace
from app.services import accounts

PW = "a-long-password-123"


def _app():
    from app.main import app

    return app


def _counts(email: str) -> dict:
    db = SessionLocal()
    try:
        u = db.query(User).filter_by(email=email).one_or_none()
        return {"user": u is not None,
                "workspaces": db.query(Workspace).filter_by(owner_id=u.id).count() if u else 0,
                "memberships": db.query(Membership).filter_by(user_id=u.id).count() if u else 0}
    finally:
        db.close()


def test_signup_creates_account_workspace_plan_and_credits(client):
    from conftest import verified_signup

    c = TestClient(_app())
    verified_signup(c, "  Ada@Example.TEST ".strip().lower(), PW, name="Ada Lovelace", workspace_name="Ada Studio")
    me = c.get("/api/auth/me").json()
    assert me["user"]["email"] == "ada@example.test" and me["user"]["name"] == "Ada Lovelace"
    assert me["user"]["email_verified"] is True
    assert me["workspace"]["name"] == "Ada Studio" and me["workspace"]["role"] == "owner"
    assert me["billing"]["plan"] == "free" and me["billing"]["balance"] == 100  # Free plan, first month's credits
    db = SessionLocal()
    u = db.query(User).filter_by(email="ada@example.test").one()
    assert u.password_hash.startswith(("scrypt$", "$argon2id$")) and PW not in u.password_hash and accounts.verify_password(PW, u.password_hash)
    ws = me["workspace"]["id"]
    assert db.query(Subscription).filter_by(workspace_id=ws).one().plan_code == "free"
    assert db.query(CreditLot).filter_by(workspace_id=ws, source="plan").count() == 1
    assert db.query(AuditLog).filter(AuditLog.action == "auth.signup", AuditLog.entity_id == str(u.id)).count() == 1
    db.close()
    # the same credentials sign in afterwards
    c2 = TestClient(_app())
    assert c2.post("/api/auth/login", json={"email": "ada@example.test", "password": PW}).status_code == 200


def test_default_studio_name(client):
    from conftest import verified_signup

    c = TestClient(_app())
    verified_signup(c, "grace@example.test", PW, name="Grace")
    assert c.get("/api/auth/me").json()["workspace"]["name"] == "Grace's studio"


@pytest.mark.parametrize("body,status,msg", [
    ({"email": "short@example.test", "password": "short"}, 400, "at least 10 characters"),
    ({"email": "not-an-email", "password": PW}, 400, "valid email"),
    ({"email": "same@example.test", "password": "same@example.test"}, 400, "can't be your email"),
    ({"email": "long@example.test", "password": PW, "name": "x" * 121}, 400, "120 characters"),
    ({"email": "long2@example.test", "password": PW, "workspace_name": "y" * 121}, 400, "120 characters"),
    ({"email": "bad@example.test", "password": PW, "invite_token": "nope"}, 404, "invalid or has expired"),
    ({"password": PW}, 422, None),
])
def test_invalid_signups_are_refused_with_clear_errors(client, body, status, msg):
    r = TestClient(_app()).post("/api/auth/signup", json=body)
    assert r.status_code == status, r.text
    if msg:
        assert msg in r.json()["detail"]
    if "email" in body and "@" in body["email"]:
        assert not _counts(body["email"].lower())["user"]  # nothing saved


def test_duplicate_email_is_a_clear_409(client):
    assert TestClient(_app()).post("/api/auth/signup", json={"email": "dup@example.test", "password": PW}).status_code == 201
    r = TestClient(_app()).post("/api/auth/signup", json={"email": "DUP@example.test ", "password": PW + "x"})
    assert r.status_code == 409 and "already exists" in r.json()["detail"]


def test_simultaneous_duplicate_signups_never_500(client):
    results: list[int] = []

    def go():
        r = TestClient(_app()).post("/api/auth/signup", json={"email": "race@example.test", "password": PW})
        results.append(r.status_code)

    ts = [threading.Thread(target=go) for _ in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(results) == [201] + [409] * 5, results
    assert _counts("race@example.test") == {"user": True, "workspaces": 1, "memberships": 1}


def test_failure_mid_signup_leaves_nothing_behind(client, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("simulated failure after the workspace was created")

    monkeypatch.setattr(accounts, "audit", boom)  # fails after user, workspace and subscription are added
    c = TestClient(_app(), raise_server_exceptions=False)
    r = c.post("/api/auth/signup", json={"email": "halfway@example.test", "password": PW, "workspace_name": "Halfway"})
    assert r.status_code == 500
    body = r.json()  # JSON with a reference, not a bare "Internal Server Error"
    assert "reference" in body["detail"] and len(body["error_id"]) == 8
    assert _counts("halfway@example.test") == {"user": False, "workspaces": 0, "memberships": 0}
    db = SessionLocal()
    assert db.query(Workspace).filter_by(name="Halfway").count() == 0
    db.close()
    monkeypatch.undo()
    r = TestClient(_app()).post("/api/auth/signup", json={"email": "halfway@example.test", "password": PW})
    assert r.status_code == 201  # the email isn't stuck half-registered


def test_signup_closed_without_invite(client):
    assert client.put("/api/admin/config", json={"billing": {"public_signup": False}}).status_code == 200
    try:
        r = TestClient(_app()).post("/api/auth/signup", json={"email": "closed@example.test", "password": PW})
        assert r.status_code == 403 and "invite" in r.json()["detail"]
    finally:
        client.put("/api/admin/config", json={"billing": {"public_signup": True}})
