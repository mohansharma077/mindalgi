"""Registration, email verification, login checks, password reset, rate limits, admin-only credentials."""
from __future__ import annotations

import json
import socket
import threading
from datetime import timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.db import SessionLocal
from app.models import AuditLog, AuthSession, AuthToken, User
from app.services import accounts, ratelimit
from conftest import OUTBOX, verified_signup

PW = "a-long-password-123"


def _app():
    from app.main import app

    return app


def new() -> TestClient:
    return TestClient(_app())


def detail(r) -> dict:
    d = r.json()["detail"]
    return d if isinstance(d, dict) else {"message": d}


def _age_tokens(email: str, purpose: str, minutes: int) -> None:
    db = SessionLocal()
    for t in db.query(AuthToken).filter_by(email=email, purpose=purpose):
        t.expires_at = t.expires_at - timedelta(minutes=minutes)
    db.commit()
    db.close()


# ---------------------------------------------------------------- registration + verification
def test_signup_creates_unverified_account_and_sends_a_real_link(client):
    c = new()
    r = c.post("/api/auth/signup", json={"name": "Vera", "email": "vera@example.test", "password": PW,
                                         "workspace_name": "Vera Studio"})
    assert r.status_code == 201 and r.json()["verification_sent"] is True
    assert "vm_session" not in r.cookies and c.get("/api/auth/me").status_code == 401  # no session yet
    db = SessionLocal()
    u = db.query(User).filter_by(email="vera@example.test").one()
    assert u.email_verified_at is None
    row = db.query(AuthToken).filter_by(user_id=u.id, purpose="verify_email").one()
    token = OUTBOX.link_token("vera@example.test", "/verify-email")
    assert row.token_hash == accounts.token_hash(token) and token not in row.token_hash  # only the hash is stored
    db.close()
    # blocked until verified, with the exact message
    r = c.post("/api/auth/login", json={"email": "vera@example.test", "password": PW})
    assert r.status_code == 403 and detail(r) == {"message": "Please verify your email before logging in.",
                                                   "code": "email_unverified"}
    assert c.post("/api/auth/verify-email", json={"token": token}).status_code == 200
    r = c.post("/api/auth/verify-email", json={"token": token})  # single use
    assert r.status_code == 400 and detail(r)["code"] == "used_token"
    r = c.post("/api/auth/login", json={"email": "vera@example.test", "password": PW})
    assert r.status_code == 200 and r.json()["redirect"] == "/"
    me = c.get("/api/auth/me").json()
    assert me["user"]["email_verified"] and me["workspace"]["name"] == "Vera Studio"


def test_duplicate_registration_is_refused(client):
    verified_signup(new(), "twice@example.test")
    r = new().post("/api/auth/signup", json={"email": "TWICE@example.test", "password": PW + "x"})
    assert r.status_code == 409


def test_expired_and_bogus_verification_links(client):
    c = new()
    c.post("/api/auth/signup", json={"email": "late@example.test", "password": PW})
    token = OUTBOX.link_token("late@example.test", "/verify-email")
    _age_tokens("late@example.test", "verify_email", get_settings().verify_token_hours * 60 + 1)
    r = c.post("/api/auth/verify-email", json={"token": token})
    assert r.status_code == 400 and detail(r)["code"] == "expired_token"
    assert detail(c.post("/api/auth/verify-email", json={"token": "not-a-real-token"}))["code"] == "invalid_token"
    # resend: generic reply, new link works, the old one is dead
    r = c.post("/api/auth/resend-verification", json={"email": "late@example.test"})
    assert r.status_code == 200
    fresh = OUTBOX.link_token("late@example.test", "/verify-email")
    assert fresh != token and c.post("/api/auth/verify-email", json={"token": fresh}).status_code == 200
    # same reply for unknown and already-verified addresses (no account discovery)
    for email in ("nobody-here@example.test", "late@example.test"):
        assert c.post("/api/auth/resend-verification", json={"email": email}).json() == r.json()


def test_unverified_sessions_cannot_use_the_studio(client):
    c = new()
    c.post("/api/auth/signup", json={"email": "sneaky.session@example.test", "password": PW})
    db = SessionLocal()
    u = db.query(User).filter_by(email="sneaky.session@example.test").one()
    token = accounts.create_session(db, u, None, None)  # e.g. a session from before verification was required
    db.close()
    c.cookies.set("vm_session", token)
    for path in ("/api/auth/me", "/api/ideas", "/api/billing/status", "/api/admin/overview"):
        r = c.get(path)
        assert r.status_code == 403 and detail(r)["code"] == "email_unverified", path


def test_signup_without_email_service_says_so_honestly(client, monkeypatch):
    from app.services import email

    monkeypatch.setattr(email, "_transport_override", None)  # no SMTP configured, no test mailbox
    r = new().post("/api/auth/signup", json={"email": "no.smtp@example.test", "password": PW})
    assert r.status_code == 201 and r.json()["verification_sent"] is False and "can't send email" in r.json()["message"]
    r = new().post("/api/auth/resend-verification", json={"email": "no.smtp@example.test"})
    assert r.status_code == 503
    # an admin can vouch for the address (audited), then they can sign in
    uid = next(u["id"] for u in client.get("/api/admin/users?q=no.smtp").json())
    assert client.post(f"/api/admin/users/{uid}/verify-email").status_code == 200
    assert new().post("/api/auth/login", json={"email": "no.smtp@example.test", "password": PW}).status_code == 200
    db = SessionLocal()
    assert db.query(AuditLog).filter_by(action="admin.email_verified", entity_id=str(uid)).count() == 1
    db.close()


# ---------------------------------------------------------------- login checks
def test_login_messages(client):
    verified_signup(new(), "known@example.test")
    r = new().post("/api/auth/login", json={"email": "unknown@example.test", "password": PW})
    assert r.status_code == 404 and detail(r)["message"] == "No account found with this email. Please create an account."
    r = new().post("/api/auth/login", json={"email": "known@example.test", "password": "wrong-password-123"})
    assert r.status_code == 401 and detail(r)["code"] == "wrong_password"
    r = new().post("/api/auth/login", json={"email": "owner@example.test", "password": "correct-horse-battery"})
    assert r.status_code == 200 and r.json() == {"ok": True, "role": "ADMIN", "redirect": "/admin"}


def test_lockout_and_rate_limits(client, monkeypatch):
    verified_signup(new(), "guessme@example.test")
    for _ in range(accounts.MAX_FAILED):
        new().post("/api/auth/login", json={"email": "guessme@example.test", "password": "nope-nope-nope"})
    r = new().post("/api/auth/login", json={"email": "guessme@example.test", "password": PW})
    assert r.status_code == 429 and detail(r)["code"] == "locked"  # right password, still locked
    monkeypatch.setattr(get_settings(), "auth_rate_limits", True)
    ratelimit.reset()
    try:
        codes = [new().post("/api/auth/forgot-password", json={"email": "someone@example.test"}).status_code
                 for _ in range(5)]
        assert codes[:3] == [200, 200, 200] and codes[3] == 429  # 3 per 15 min per address
        # the per-IP limit uses the browser's address passed on by the local proxy
        hdr = {"x-forwarded-for": "203.0.113.9"}
        codes = [new().post("/api/auth/login", json={"email": f"x{i}@example.test", "password": PW}, headers=hdr).status_code
                 for i in range(31)]
        assert codes[-1] == 429 and new().post("/api/auth/login", json={"email": "y@example.test", "password": PW},
                                               headers={"x-forwarded-for": "203.0.113.10"}).status_code == 404
    finally:
        ratelimit.reset()


# ---------------------------------------------------------------- forgot / reset password
def test_forgot_password_end_to_end(client):
    c = new()
    verified_signup(c, "forgetful@example.test")
    other = new()
    other.post("/api/auth/login", json={"email": "forgetful@example.test", "password": PW})
    r1 = new().post("/api/auth/forgot-password", json={"email": "forgetful@example.test"})
    r2 = new().post("/api/auth/forgot-password", json={"email": "not-registered@example.test"})
    assert r1.status_code == r2.status_code == 200 and r1.json() == r2.json()  # identical either way
    token = OUTBOX.link_token("forgetful@example.test", "/reset-password")
    assert "a-long-password" not in OUTBOX[-1].get_body(("plain",)).get_content()  # never a password by email
    assert new().post("/api/auth/reset-password/check", json={"token": token}).status_code == 200
    r = new().post("/api/auth/reset-password", json={"token": token, "password": "short"})
    assert r.status_code == 400 and "10 characters" in r.text  # and the token is still usable
    r = new().post("/api/auth/reset-password", json={"token": token, "password": "brand-new-password-1"})
    assert r.status_code == 200
    changed = OUTBOX[-1]
    assert changed["To"] == "forgetful@example.test" and "was changed" in changed["Subject"]
    assert c.get("/api/auth/me").status_code == 401 and other.get("/api/auth/me").status_code == 401  # all signed out
    r = new().post("/api/auth/reset-password", json={"token": token, "password": "another-password-22"})
    assert r.status_code == 400 and detail(r)["code"] == "used_token"
    assert new().post("/api/auth/login", json={"email": "forgetful@example.test", "password": PW}).status_code == 401
    assert new().post("/api/auth/login", json={"email": "forgetful@example.test",
                                               "password": "brand-new-password-1"}).status_code == 200


def test_reset_links_expire_and_older_links_die(client):
    verified_signup(new(), "slowpoke@example.test")
    new().post("/api/auth/forgot-password", json={"email": "slowpoke@example.test"})
    first = OUTBOX.link_token("slowpoke@example.test", "/reset-password")
    new().post("/api/auth/forgot-password", json={"email": "slowpoke@example.test"})
    second = OUTBOX.link_token("slowpoke@example.test", "/reset-password")
    assert detail(new().post("/api/auth/reset-password", json={"token": first, "password": "whatever-password-1"}))["code"] == "used_token"
    _age_tokens("slowpoke@example.test", "reset_password", get_settings().reset_token_minutes + 1)
    r = new().post("/api/auth/reset-password", json={"token": second, "password": "whatever-password-1"})
    assert r.status_code == 400 and detail(r)["code"] == "expired_token"


def test_reset_verifies_an_unverified_address(client):
    new().post("/api/auth/signup", json={"email": "lost.link@example.test", "password": PW})
    new().post("/api/auth/forgot-password", json={"email": "lost.link@example.test"})
    token = OUTBOX.link_token("lost.link@example.test", "/reset-password")
    assert new().post("/api/auth/reset-password", json={"token": token, "password": "fresh-password-123"}).status_code == 200
    assert new().post("/api/auth/login", json={"email": "lost.link@example.test", "password": "fresh-password-123"}).status_code == 200


# ---------------------------------------------------------------- credentials: admin only, never revealed
SECRET = "sk-ant-api03-THISISAVERYSECRETVALUE9876"


def test_admin_manages_credentials_masked(client):
    r = client.put("/api/admin/integrations/credentials/ANTHROPIC_API_KEY", json={"value": SECRET})
    assert r.status_code == 200 and r.json()["hint"] == "sk-••••••••9876" and SECRET not in r.text
    listing = client.get("/api/admin/integrations")
    assert listing.status_code == 200 and SECRET not in listing.text and "THISISAVERY" not in listing.text
    anth = next(i for i in listing.json()["integrations"] if i["id"] == "anthropic")
    assert anth["configured"] and anth["enabled"]
    # rotate, then disable: services see no key while it's off
    client.put("/api/admin/integrations/credentials/ANTHROPIC_API_KEY", json={"value": SECRET + "X"})
    from app.security import get_secret

    assert client.patch("/api/admin/integrations/anthropic", json={"enabled": False}).status_code == 200
    db = SessionLocal()
    assert get_secret(db, "ANTHROPIC_API_KEY") is None
    db.close()
    client.patch("/api/admin/integrations/anthropic", json={"enabled": True})
    db = SessionLocal()
    assert get_secret(db, "ANTHROPIC_API_KEY") == SECRET + "X"
    actions = [a.action for a in db.query(AuditLog).filter(AuditLog.entity_id.in_(["ANTHROPIC_API_KEY", "anthropic"]))]
    assert {"credential.rotate", "admin.integration_disable", "admin.integration_enable"} <= set(actions)
    assert not any(SECRET in json.dumps(a.details or {}) for a in db.query(AuditLog))  # never in the audit log
    db.close()
    assert client.delete("/api/admin/integrations/credentials/ANTHROPIC_API_KEY").json()["deleted"] is True


def test_users_cannot_see_or_change_credentials(client):
    client.put("/api/admin/integrations/credentials/OPENAI_API_KEY", json={"value": "sk-proj-USERMUSTNEVERSEE4321"})
    c = new()
    verified_signup(c, "curious@example.test")
    for method, path, body in [("get", "/api/admin/integrations", None), ("get", "/api/credentials", None),
                               ("put", "/api/admin/integrations/credentials/OPENAI_API_KEY", {"value": "mine"}),
                               ("delete", "/api/admin/integrations/credentials/OPENAI_API_KEY", None),
                               ("post", "/api/admin/integrations/openai/test", None),
                               ("patch", "/api/admin/integrations/openai", {"enabled": False})]:
        r = getattr(c, method)(path, **({"json": body} if body else {}))
        assert r.status_code == 403, (method, path)
    for path in ("/api/auth/me", "/api/settings", "/api/permissions", "/api/billing/status", "/api/audit"):
        assert "USERMUSTNEVERSEE" not in c.get(path).text, path
    client.delete("/api/admin/integrations/credentials/OPENAI_API_KEY")


def test_connectivity_tests_report_what_the_provider_said(client, monkeypatch):
    from app.services import integrations

    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.headers.get("x-api-key") == "sk-ant-api03-GOODKEYGOODKEY1111":
            return httpx.Response(200, json={"data": [{"id": "claude"}]})
        return httpx.Response(401, json={"error": {"message": "invalid x-api-key"}})

    monkeypatch.setattr(integrations, "_transport", httpx.MockTransport(handler))
    r = client.post("/api/admin/integrations/anthropic/test").json()
    assert r["ok"] is False and "isn't set" in r["message"]  # nothing stored: says so, no request made
    assert not seen
    client.put("/api/admin/integrations/credentials/ANTHROPIC_API_KEY", json={"value": "sk-ant-api03-BADKEYBADKEY2222"})
    r = client.post("/api/admin/integrations/anthropic/test").json()
    assert r["ok"] is False and "rejected" in r["message"] and "BADKEY" not in r["message"]
    assert seen[-1].url.host == "api.anthropic.com" and seen[-1].url.path == "/v1/models"
    client.put("/api/admin/integrations/credentials/ANTHROPIC_API_KEY", json={"value": "sk-ant-api03-GOODKEYGOODKEY1111"})
    r = client.post("/api/admin/integrations/anthropic/test").json()
    assert r["ok"] is True
    last = next(i for i in client.get("/api/admin/integrations").json()["integrations"] if i["id"] == "anthropic")["last_test"]
    assert last["ok"] is True
    assert client.post("/api/admin/integrations/fal/test").json()["ok"] is None  # no free check: says so
    client.delete("/api/admin/integrations/credentials/ANTHROPIC_API_KEY")


def test_secrets_are_redacted_from_logs_and_errors(caplog):
    import logging

    from app.security import redact

    import app.main  # noqa: F401 - installs log redaction

    logging.getLogger("mindalgi.test").error("provider said: bad key %s", "sk-proj-LEAKYLEAKYLEAKY9999")
    assert "LEAKY" not in caplog.text and "[redacted]" in caplog.text
    assert "hunter2hunter2" not in redact("password=hunter2hunter2 failed")


# ---------------------------------------------------------------- real SMTP (local server, real smtplib path)
class _MiniSMTP(threading.Thread):
    """Just enough SMTP to receive one message over a real socket."""

    def __init__(self):
        super().__init__(daemon=True)
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(1)
        self.port = self.sock.getsockname()[1]
        self.messages: list[str] = []

    def run(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            f = conn.makefile("rwb")
            f.write(b"220 mini ESMTP\r\n"); f.flush()
            data, buf = False, []
            for raw in f:
                line = raw.decode(errors="replace").rstrip("\r\n")
                if data:
                    if line == ".":
                        self.messages.append("\n".join(buf)); data = False
                        f.write(b"250 queued\r\n")
                    else:
                        buf.append(line)
                elif line.upper().startswith(("EHLO", "HELO")):
                    f.write(b"250 mini\r\n")
                elif line.upper() == "DATA":
                    data, buf = True, []
                    f.write(b"354 go\r\n")
                elif line.upper() == "QUIT":
                    f.write(b"221 bye\r\n"); f.flush(); break
                else:
                    f.write(b"250 ok\r\n")
                f.flush()
            conn.close()


def test_real_smtp_delivery(client, monkeypatch):
    from app.services import email

    server = _MiniSMTP()
    server.start()
    monkeypatch.setattr(email, "_transport_override", None)
    for name, value in (("SMTP_HOST", "127.0.0.1"), ("SMTP_PORT", str(server.port)), ("SMTP_SECURITY", "none"),
                        ("SMTP_FROM", "Mindalgi <no-reply@mindalgi.test>"), ("SMTP_REPLY_TO", "studio.inbox@example.test")):
        assert client.put(f"/api/admin/integrations/credentials/{name}", json={"value": value}).status_code == 200
    assert client.put("/api/admin/integrations/credentials/SMTP_REPLY_TO", json={"value": "not an address"}).status_code == 400
    try:
        r = client.post("/api/admin/integrations/smtp/test").json()
        assert r["ok"] is True and "Connected" in r["message"]
        r = new().post("/api/auth/signup", json={"email": "smtp.person@example.test", "password": PW})
        assert r.json()["verification_sent"] is True
        assert len(server.messages) == 1 and "/verify-email#token=" in server.messages[0]
        assert "Reply-To: studio.inbox@example.test" in server.messages[0]
        # A free-mail From address through a non-Gmail server would be rejected on send: the test says so.
        client.put("/api/admin/integrations/credentials/SMTP_FROM", json={"value": "Mindalgi <someone@gmail.com>"})
        r = client.post("/api/admin/integrations/smtp/test").json()
        assert r["ok"] is False and "domain you own" in r["message"]
    finally:
        for name in ("SMTP_HOST", "SMTP_PORT", "SMTP_SECURITY", "SMTP_FROM", "SMTP_REPLY_TO"):
            client.delete(f"/api/admin/integrations/credentials/{name}")
        server.sock.close()


def test_old_hashes_upgrade_to_argon2id_at_sign_in(client, monkeypatch):
    from argon2 import PasswordHasher

    verified_signup(new(), "upgrade.me@example.test")  # hashed with test-speed scrypt
    db = SessionLocal()
    assert db.query(User).filter_by(email="upgrade.me@example.test").one().password_hash.startswith("scrypt$")
    db.close()
    monkeypatch.setattr(accounts, "_ARGON2", PasswordHasher())  # the production setting
    assert new().post("/api/auth/login", json={"email": "upgrade.me@example.test", "password": PW}).status_code == 200
    db = SessionLocal()
    h = db.query(User).filter_by(email="upgrade.me@example.test").one().password_hash
    db.close()
    assert h.startswith("$argon2id$") and accounts.verify_password(PW, h) and not accounts.verify_password("wrong-one-123", h)
    assert new().post("/api/auth/login", json={"email": "upgrade.me@example.test", "password": PW}).status_code == 200


def test_redaction_keeps_log_arguments_for_formatters():
    """uvicorn's access formatter unpacks record.args; redaction must not collapse them."""
    import logging

    import app.main  # noqa: F401

    rec = logging.getLogRecordFactory()("uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d',
                                         ("127.0.0.1:1", "GET", "/x?key=sk-proj-ABCDEFGHIJKLMNOP1234", "1.1", 200), None)
    assert isinstance(rec.args, tuple) and len(rec.args) == 5
    assert "ABCDEFGHIJ" not in rec.getMessage() and rec.args[4] == 200


def test_client_ip_prefers_cloudflare_header_only_from_local_proxy():
    from types import SimpleNamespace

    from app.services.ratelimit import client_ip

    def req(peer, **headers):
        return SimpleNamespace(client=SimpleNamespace(host=peer), headers={k.replace("_", "-"): v for k, v in headers.items()})

    # Through Cloudflare -> Next.js (local) -> backend: Cloudflare's header names the visitor.
    assert client_ip(req("127.0.0.1", cf_connecting_ip="203.0.113.7", x_forwarded_for="6.6.6.6, 203.0.113.7")) == "203.0.113.7"
    assert client_ip(req("127.0.0.1", x_forwarded_for="198.51.100.2")) == "198.51.100.2"
    # A direct (non-local) caller can't pick its own address with either header.
    assert client_ip(req("192.0.2.50", cf_connecting_ip="1.1.1.1", x_forwarded_for="1.1.1.1")) == "192.0.2.50"
