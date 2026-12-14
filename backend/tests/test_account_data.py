"""Your data: download a copy (export) and delete your account."""
from __future__ import annotations

import json

from fastapi.testclient import TestClient

from app.config import get_settings
from app.db import SessionLocal
from app.models import Asset, AuditLog, Membership, User, Workspace, WorkspaceSetting
from conftest import OUTBOX, verified_signup

PW = "a-long-password-123"


def _app():
    from app.main import app

    return app


def _me(c) -> dict:
    return c.get("/api/auth/me").json()


def _seed(ws_id: int, name: str) -> tuple:
    """A setting and an asset whose file lives in the media folder."""
    media = get_settings().media_dir
    f = media / "images" / f"{name}.png"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(b"png")
    db = SessionLocal()
    db.add(WorkspaceSetting(workspace_id=ws_id, key="brand", value={"voice": f"{name} voice"}))
    db.add(Asset(workspace_id=ws_id, kind="image", provider="test", path=str(f)))
    db.commit()
    db.close()
    return f


def test_export_contains_your_data_and_no_secrets():
    with TestClient(_app()) as c:
        verified_signup(c, "exporter@example.test", PW, name="Ex Porter")
        ws = _me(c)["workspace"]["id"]
        _seed(ws, "export-pic")
        r = c.get("/api/account/export")
        assert r.status_code == 200
        assert "attachment" in r.headers["content-disposition"]
        data = r.json()
        assert data["account"]["email"] == "exporter@example.test"
        assert data["account"]["name"] == "Ex Porter"
        content = data["owned_workspaces"][0]["content"]
        assert content["workspace_settings"][0]["value"] == {"voice": "export-pic voice"}
        assert content["assets"][0]["kind"] == "image"
        text = r.text
        for secret in ("password_hash", "token_hash", "access_token_enc", "refresh_token_enc", "$argon2", "scrypt$"):
            assert secret not in text
        # Signed-out visitors get nothing.
        with TestClient(_app()) as anon:
            assert anon.get("/api/account/export").status_code == 401


def test_delete_needs_password_and_confirmation():
    with TestClient(_app()) as c:
        verified_signup(c, "careful@example.test", PW)
        assert c.post("/api/account/delete", json={"password": "wrong-password-1", "confirm": "DELETE"}).status_code == 401
        assert c.post("/api/account/delete", json={"password": PW, "confirm": "yes"}).status_code == 400
        assert c.get("/api/auth/me").status_code == 200  # still here


def test_delete_is_blocked_while_others_share_your_workspace():
    with TestClient(_app()) as c:
        verified_signup(c, "sharer@example.test", PW)
        ws = _me(c)["workspace"]["id"]
        with TestClient(_app()) as mate:
            verified_signup(mate, "teammate@example.test", PW)
            mate_id = _me(mate)["user"]["id"]
        db = SessionLocal()
        db.add(Membership(workspace_id=ws, user_id=mate_id, role="editor"))
        db.commit()
        db.close()
        status = c.get("/api/account/deletion").json()
        assert any("other member" in b for b in status["blockers"])
        r = c.post("/api/account/delete", json={"password": PW, "confirm": "DELETE"})
        assert r.status_code == 409 and "Remove them in Team" in r.json()["detail"]


def test_last_admin_cannot_delete_themselves(client):
    db = SessionLocal()
    other_admins = db.query(User).filter(User.role == "ADMIN", User.is_active.is_(True),
                                         User.email != "owner@example.test").count()
    db.close()
    blockers = client.get("/api/account/deletion").json()["blockers"]
    if other_admins == 0:
        assert any("only admin" in b for b in blockers)
        assert client.post("/api/account/delete", json={"password": "correct-horse-battery",
                                                        "confirm": "DELETE"}).status_code == 409


def test_delete_removes_account_content_and_files():
    addr = "leaving@example.test"
    with TestClient(_app()) as c:
        verified_signup(c, addr, PW, name="Leaver")
        me = _me(c)
        uid, ws = me["user"]["id"], me["workspace"]["id"]
        own_file = _seed(ws, "leaving-pic")
        # Another workspace points at a shared file: it must survive.
        with TestClient(_app()) as other:
            verified_signup(other, "stayer@example.test", PW)
            other_ws = _me(other)["workspace"]["id"]
        shared = get_settings().media_dir / "images" / "shared.png"
        shared.write_bytes(b"png")
        db = SessionLocal()
        db.add(Asset(workspace_id=ws, kind="image", provider="test", path=str(shared)))
        db.add(Asset(workspace_id=other_ws, kind="image", provider="test", path=str(shared)))
        db.commit()
        db.close()

        before = len(OUTBOX)
        r = c.post("/api/account/delete", json={"password": PW, "confirm": "delete"})
        assert r.status_code == 200, r.text
        assert r.json()["workspaces_deleted"] == 1
        assert c.get("/api/auth/me").status_code == 401  # signed out

    assert not own_file.exists()
    assert shared.exists()
    db = SessionLocal()
    u = db.get(User, uid)
    assert u.email == f"deleted-{uid}@deleted.invalid" and u.name == "" and not u.is_active and u.deleted_at
    assert db.query(WorkspaceSetting).filter_by(workspace_id=ws).count() == 0
    assert db.query(Asset).filter_by(workspace_id=ws).count() == 0
    assert db.query(Asset).filter_by(workspace_id=other_ws).count() == 1
    w = db.get(Workspace, ws)
    assert not w.is_active and w.name.startswith("Deleted workspace")
    assert db.query(Membership).filter_by(user_id=uid).count() == 0
    logged = db.query(AuditLog).filter_by(action="account.deleted", entity_id=str(uid)).one()
    assert addr not in json.dumps(logged.details)
    db.close()

    notice = [m for m in OUTBOX[before:] if m["To"] == addr]
    assert notice and "was deleted" in notice[-1]["Subject"]

    with TestClient(_app()) as c:
        assert c.post("/api/auth/login", json={"email": addr, "password": PW}).status_code == 404  # no such account
        verified_signup(c, addr, PW)  # the address is free to use again
