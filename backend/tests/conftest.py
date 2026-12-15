import os
import tempfile
from pathlib import Path

_tmp = Path(tempfile.mkdtemp(prefix="mindalgi_test_"))
os.environ["DATABASE_URL"] = f"sqlite:///{(_tmp / 'test.db').as_posix()}"
os.environ["MEDIA_DIR"] = str(_tmp / "media")
os.environ["WORKER_ENABLED"] = "false"
# The live backend/.env says production (secure cookies, https URLs); tests talk plain http to a test client.
os.environ["ENVIRONMENT"] = "development"
os.environ["FRONTEND_ORIGIN"] = "http://localhost:3000"
os.environ["PUBLIC_BACKEND_URL"] = "http://localhost:8000"
os.environ["RATE_LIMIT_PER_MINUTE"] = "100000"
os.environ["AUTH_RATE_LIMITS"] = "false"  # test_auth switches them on where it tests them
os.environ["VIRALMIND_MASTER_KEY"] = "7KSI8rnQiPCmEzMl5BxDuNoYbfum8avDxZdcyPZAWzA="
for k in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "REPLICATE_API_TOKEN", "FAL_KEY", "RUNWAYML_API_SECRET", "ELEVENLABS_API_KEY",
          "TIKTOK_CLIENT_KEY", "TIKTOK_CLIENT_SECRET", "APP_ACCESS_TOKEN",
          "STRIPE_SECRET_KEY", "STRIPE_WEBHOOK_SECRET", "SMTP_HOST", "SMTP_FROM", "SMTP_PASSWORD"):
    os.environ.pop(k, None)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


OWNER = {"email": "owner@example.test", "password": "correct-horse-battery", "name": "Owner"}

# Cheaper password hashing in tests only (production uses Argon2id / scrypt N=2^17).
from app.services import accounts as _accounts  # noqa: E402

_accounts._N = 2 ** 12
_accounts._ARGON2 = None


class Outbox(list):
    """Captures email instead of sending it (the real SMTP path is exercised in test_auth with a local server)."""

    def __call__(self, msg):
        self.append(msg)

    def link_token(self, to: str, purpose_path: str) -> str:
        import re

        for msg in reversed(self):
            if msg["To"] == to:
                body = msg.get_body(("plain",)).get_content()
                m = re.search(re.escape(purpose_path) + r"#token=([A-Za-z0-9_\-]+)", body)
                if m:
                    return m.group(1)
        raise AssertionError(f"no {purpose_path} email to {to}")


OUTBOX = Outbox()
from app.services import email as _email  # noqa: E402

_email._transport_override = OUTBOX


def verified_signup(c, email: str, password: str = "a-long-password-123", name: str = "", **extra):
    """Public sign-up, then open the emailed link, then sign in: the real user journey."""
    r = c.post("/api/auth/signup", json={"email": email, "password": password, "name": name, **extra})
    assert r.status_code == 201, r.text
    assert r.json()["verification_sent"] is True
    v = c.post("/api/auth/verify-email", json={"token": OUTBOX.link_token(email, "/verify-email")})
    assert v.status_code == 200, v.text
    r = c.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r


@pytest.fixture(scope="session")
def client():
    """Signed in as the first account (platform admin, owner of workspace 1)."""
    from app.main import app
    with TestClient(app) as c:
        # Admins are created through the controlled path (as `python -m app.manage create-admin` does),
        # never by public sign-up. It also takes over pre-account test data, like --adopt-legacy.
        from app.db import SessionLocal
        from app.models import User
        from app.services import accounts

        db = SessionLocal()
        if not db.query(User).filter_by(email=OWNER["email"]).first():
            u = accounts.create_account(db, email=OWNER["email"], password=OWNER["password"], name=OWNER["name"],
                                        role="ADMIN", actor="test", verified=True)
            accounts.adopt_existing_data(db, u.active_workspace_id)
        db.close()
        r = c.post("/api/auth/login", json={"email": OWNER["email"], "password": OWNER["password"]})
        assert r.status_code in (200, 201), r.text
        yield c


@pytest.fixture()
def db():
    from app.db import SessionLocal, init_db
    init_db()
    s = SessionLocal()
    yield s
    s.close()


@pytest.fixture(scope="session")
def fake(client):
    """One simulated Stripe for the whole run (plans keep the product/price ids it created)."""
    from datetime import timedelta

    import app.models as models
    from app.db import SessionLocal
    from app.security import set_secret
    from app.services import stripe_gateway as sg

    from fake_stripe import WEBHOOK_SECRET, FakeStripe

    f = FakeStripe(client)
    sg.set_override(f)
    db = SessionLocal()
    set_secret(db, "STRIPE_WEBHOOK_SECRET", WEBHOOK_SECRET)
    db.close()
    r = client.post("/api/admin/stripe/sync")  # the admin publishes the catalogue to Stripe
    assert r.status_code == 200, r.text
    yield f
    sg.set_override(None)
    models._clock_offset = timedelta(0)
