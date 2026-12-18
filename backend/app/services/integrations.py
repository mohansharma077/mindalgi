"""Live connectivity checks for each integration (Admin → Integrations → Test).

Every check is a real request to the provider using the stored credential, chosen to be free and to change
nothing: list models, read the account, fetch an app token. The result is exactly what the provider said;
where no such check exists the result says so instead of guessing. Secrets never appear in the result.
"""
from __future__ import annotations

import time

import httpx
from sqlalchemy.orm import Session

from ..models import utcnow
from ..security import INTEGRATIONS, KNOWN_CREDENTIALS, audit, get_secret, integration_state, redact, \
    save_integration_state

TIMEOUT = 15.0
# Tests replace this with an httpx.MockTransport; production uses the real network.
_transport: httpx.BaseTransport | None = None


class Missing(Exception):
    pass


def _need(db: Session, name: str) -> str:
    v = get_secret(db, name, ignore_disabled=True)
    if not v:
        raise Missing(f"{KNOWN_CREDENTIALS[name]['label']} isn't set")
    return v


def _http(method: str, url: str, **kw) -> httpx.Response:
    with httpx.Client(timeout=TIMEOUT, transport=_transport) as c:
        return c.request(method, url, **kw)


def _ok_or_raise(r: httpx.Response, what: str) -> None:
    if r.status_code in (401, 403):
        raise RuntimeError(f"{what} rejected the credential (HTTP {r.status_code})")
    if r.status_code >= 400:
        detail = r.text[:200].replace("\n", " ")
        raise RuntimeError(f"{what} answered HTTP {r.status_code}: {detail}")


# ---------------------------------------------------------------- one function per provider
def _anthropic(db):
    r = _http("GET", "https://api.anthropic.com/v1/models", params={"limit": 1},
              headers={"x-api-key": _need(db, "ANTHROPIC_API_KEY"), "anthropic-version": "2023-06-01"})
    _ok_or_raise(r, "Anthropic")
    return "Key accepted (listed models, no charge)"


def _openai(db):
    r = _http("GET", "https://api.openai.com/v1/models", headers={"Authorization": f"Bearer {_need(db, 'OPENAI_API_KEY')}"})
    _ok_or_raise(r, "OpenAI")
    return "Key accepted (listed models, no charge)"


def _replicate(db):
    r = _http("GET", "https://api.replicate.com/v1/account",
              headers={"Authorization": f"Bearer {_need(db, 'REPLICATE_API_TOKEN')}"})
    _ok_or_raise(r, "Replicate")
    return f"Token accepted (account {r.json().get('username', '?')})"


def _cloudflare_ai(db):
    token = _need(db, "CLOUDFLARE_API_TOKEN")
    r = _http("GET", "https://api.cloudflare.com/client/v4/user/tokens/verify", headers={"Authorization": f"Bearer {token}"})
    _ok_or_raise(r, "Cloudflare")
    acct = _need(db, "CLOUDFLARE_ACCOUNT_ID")
    # lists models (free, changes nothing): proves the token can use Workers AI on this account
    r = _http("GET", f"https://api.cloudflare.com/client/v4/accounts/{acct}/ai/models/search",
              params={"search": "flux-1-schnell", "per_page": 1}, headers={"Authorization": f"Bearer {token}"})
    _ok_or_raise(r, "Cloudflare Workers AI")
    return "Token accepted and Workers AI is reachable on this account (no images were made)"


def _runway(db):
    r = _http("GET", "https://api.dev.runwayml.com/v1/organization",
              headers={"Authorization": f"Bearer {_need(db, 'RUNWAYML_API_SECRET')}", "X-Runway-Version": "2024-11-06"})
    _ok_or_raise(r, "Runway")
    bal = r.json().get("creditBalance")
    return "Secret accepted" + (f" ({bal} credits left)" if bal is not None else "")


def _elevenlabs(db):
    r = _http("GET", "https://api.elevenlabs.io/v1/user", headers={"xi-api-key": _need(db, "ELEVENLABS_API_KEY")})
    _ok_or_raise(r, "ElevenLabs")
    return "Key accepted"


def _youtube(db):
    r = _http("GET", "https://www.googleapis.com/youtube/v3/videoCategories",
              params={"part": "snippet", "regionCode": "GB", "key": _need(db, "YOUTUBE_API_KEY")})
    _ok_or_raise(r, "YouTube")
    return "Key accepted (1 quota unit used)"


def _newsapi(db):
    r = _http("GET", "https://newsapi.org/v2/top-headlines", params={"country": "us", "pageSize": 1},
              headers={"X-Api-Key": _need(db, "NEWSAPI_KEY")})
    _ok_or_raise(r, "NewsAPI")
    return "Key accepted (1 request of your daily quota used)"


def _tiktok(db):
    r = _http("POST", "https://open.tiktokapis.com/v2/oauth/token/",
              data={"client_key": _need(db, "TIKTOK_CLIENT_KEY"), "client_secret": _need(db, "TIKTOK_CLIENT_SECRET"),
                    "grant_type": "client_credentials"},
              headers={"Content-Type": "application/x-www-form-urlencoded"})
    _ok_or_raise(r, "TikTok")
    body = r.json()
    if not body.get("access_token"):
        raise RuntimeError(f"TikTok refused the app credentials: {body.get('error_description') or body.get('error') or 'no token'}")
    return "Client key and secret accepted (app token issued). Publishing also needs your app's approved scopes."


def _stripe(db):
    key = _need(db, "STRIPE_SECRET_KEY")
    r = _http("GET", "https://api.stripe.com/v1/balance", auth=(key, ""))
    _ok_or_raise(r, "Stripe")
    mode = "live" if r.json().get("livemode") else "test"
    hook = get_secret(db, "STRIPE_WEBHOOK_SECRET", ignore_disabled=True)
    note = "" if hook else " · webhook signing secret not set yet"
    if hook and not hook.startswith("whsec_"):
        note = " · the webhook secret doesn't look like a whsec_ value"
    return f"Secret key accepted ({mode} mode){note}. The webhook secret is confirmed when Stripe sends an event."


def _smtp(db):
    from . import email

    try:
        return email.check_connection(db)
    except email.EmailNotConfigured as e:
        raise Missing(str(e)) from e
    except email.EmailSendError as e:
        raise RuntimeError(str(e)) from e


CHECKS = {"anthropic": _anthropic, "openai": _openai, "replicate": _replicate, "cloudflare_ai": _cloudflare_ai,
          "runway": _runway,
          "elevenlabs": _elevenlabs, "youtube": _youtube, "newsapi": _newsapi, "tiktok": _tiktok,
          "stripe": _stripe, "smtp": _smtp}


def test(db: Session, integration: str, *, actor: str) -> dict:
    meta = INTEGRATIONS[integration]
    started = time.monotonic()
    if not meta.get("test"):
        result = {"ok": None, "message": "This provider has no free check that changes nothing, so it isn't tested "
                                         "here. The key is used (and any error shown) the first time it's needed."}
    else:
        try:
            result = {"ok": True, "message": CHECKS[meta["test"]](db)}
        except Missing as e:
            result = {"ok": False, "message": str(e)}
        except httpx.HTTPError as e:
            result = {"ok": False, "message": f"Couldn't reach the provider: {type(e).__name__}"}
        except Exception as e:  # noqa: BLE001 - report whatever the provider said, minus secrets
            result = {"ok": False, "message": str(e)}
    result["message"] = redact(result["message"])[:400]
    result["at"] = utcnow().isoformat()
    result["ms"] = int((time.monotonic() - started) * 1000)
    st = integration_state(db)
    st.setdefault(integration, {})["last_test"] = result
    save_integration_state(db, st)
    audit(db, "admin.integration_test", "integration", integration, {"ok": result["ok"]}, actor=actor)
    db.commit()
    return result


def overview(db: Session) -> list[dict]:
    from ..security import secret_status

    creds = secret_status(db)
    st = integration_state(db)
    out = []
    for key, meta in INTEGRATIONS.items():
        fields = [c for c in creds if c.get("integration") == key]
        required = [f for f in fields if f["name"] not in OPTIONAL_FIELDS]
        by_name = {f["name"]: f["configured"] for f in fields}
        # A username without its password can't sign in: not configured yet.
        half_login = key == "smtp" and by_name.get("SMTP_USERNAME") and not by_name.get("SMTP_PASSWORD")
        out.append({"id": key, **meta, "testable": bool(meta.get("test")),
                    "enabled": st.get(key, {}).get("enabled", True),
                    "configured": all(f["configured"] for f in required) and not half_login,
                    "last_test": st.get(key, {}).get("last_test"), "fields": fields})
    return out


# Not needed for an integration to count as configured.
OPTIONAL_FIELDS = {"SMTP_PORT", "SMTP_SECURITY", "SMTP_USERNAME", "SMTP_PASSWORD", "SMTP_REPLY_TO", "STRIPE_WEBHOOK_SECRET"}


def set_enabled(db: Session, integration: str, enabled: bool, *, actor: str) -> None:
    st = integration_state(db)
    st.setdefault(integration, {})["enabled"] = bool(enabled)
    save_integration_state(db, st)
    audit(db, "admin.integration_" + ("enable" if enabled else "disable"), "integration", integration, actor=actor)
    db.commit()
