"""Encryption of secrets at rest, credential vault, audit logging, access token check."""
from __future__ import annotations

import os
import re
import secrets as _secrets
import threading
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken
from fastapi import Header, HTTPException, Request
from sqlalchemy.orm import Session

from .config import DATA_DIR, get_settings
from .models import AppSetting, AuditLog, Credential, utcnow

# Integrations an admin can switch on/off and test (Admin → Integrations). `test` says how connectivity is
# checked (services/integrations.py); None = no free, side-effect-free check exists for that provider.
INTEGRATIONS: dict[str, dict] = {
    "anthropic": {"label": "Anthropic (Claude)", "group": "AI", "test": "anthropic"},
    "openai": {"label": "OpenAI", "group": "AI media", "test": "openai"},
    "replicate": {"label": "Replicate", "group": "AI media", "test": "replicate"},
    "cloudflare_ai": {"label": "Cloudflare Workers AI", "group": "AI media", "test": "cloudflare_ai"},
    "runway": {"label": "Runway", "group": "AI media", "test": "runway"},
    "fal": {"label": "fal.ai", "group": "AI media", "test": None},
    "elevenlabs": {"label": "ElevenLabs", "group": "AI media", "test": "elevenlabs"},
    "youtube": {"label": "YouTube Data API", "group": "Research", "test": "youtube"},
    "newsapi": {"label": "NewsAPI", "group": "Research", "test": "newsapi"},
    "tiktok_research": {"label": "TikTok Research API", "group": "Research", "test": None},
    "tiktok": {"label": "TikTok (login & publishing)", "group": "TikTok", "test": "tiktok"},
    "stripe": {"label": "Stripe payments", "group": "Billing", "test": "stripe"},
    "smtp": {"label": "Email (SMTP)", "group": "Email", "test": "smtp"},
}

# Every credential the app knows about, with where to get it. Shown in Admin → Integrations.
# `secret: False` marks plain configuration (a host name, a port) that may be shown in full.
KNOWN_CREDENTIALS: dict[str, dict] = {
    "ANTHROPIC_API_KEY": {"integration": "anthropic", "group": "AI", "label": "Anthropic (Claude) API key",
                          "help": "console.anthropic.com -> API keys. Powers research synthesis, ideas, scripts, strategy."},
    "OPENAI_API_KEY": {"integration": "openai", "group": "Media", "label": "OpenAI API key",
                       "help": "Optional. Image generation (gpt-image-1) and TTS voices."},
    "REPLICATE_API_TOKEN": {"integration": "replicate", "group": "Media", "label": "Replicate API token",
                            "help": "Optional. Text-to-image (FLUX) and image-to-video models."},
    "CLOUDFLARE_ACCOUNT_ID": {"integration": "cloudflare_ai", "group": "Media", "label": "Cloudflare account ID",
                              "secret": False,
                              "help": "Free AI images (FLUX schnell) from a daily allowance. dash.cloudflare.com -> "
                                      "AI -> Workers AI -> Use REST API -> copy the account ID."},
    "CLOUDFLARE_API_TOKEN": {"integration": "cloudflare_ai", "group": "Media", "label": "Cloudflare Workers AI API token",
                             "help": "Same page -> Create a Workers AI API Token (permissions: Workers AI Read and Edit). "
                                     "Free daily allowance; on the Workers Free plan extra use is refused, never billed."},
    "RUNWAYML_API_SECRET": {"integration": "runway", "group": "Media", "label": "Runway API secret",
                            "help": "Optional. dev.runwayml.com -> API keys (buy credits there). AI video: Gen-4 Turbo image-to-video ($0.05/s), Gen-4.5 text-to-video ($0.12/s)."},
    "FAL_KEY": {"integration": "fal", "group": "Media", "label": "fal.ai API key",
                "help": "Optional. Fast FLUX images, and Kling v3 Pro text-to-video / image-to-video ($0.14/s)."},
    "ELEVENLABS_API_KEY": {"integration": "elevenlabs", "group": "Media", "label": "ElevenLabs API key",
                           "help": "Optional. Premium, licensed voices with word-level timestamps."},
    "YOUTUBE_API_KEY": {"integration": "youtube", "group": "Research", "label": "YouTube Data API key",
                        "help": "Optional. Trending Shorts/videos signal (Google Cloud console)."},
    "NEWSAPI_KEY": {"integration": "newsapi", "group": "Research", "label": "NewsAPI key",
                    "help": "Optional. Emerging news conversations (newsapi.org)."},
    "TIKTOK_CLIENT_KEY": {"integration": "tiktok", "group": "TikTok", "label": "TikTok client key",
                          "help": "developers.tiktok.com -> your app. Required for OAuth + publishing."},
    "TIKTOK_CLIENT_SECRET": {"integration": "tiktok", "group": "TikTok", "label": "TikTok client secret",
                             "help": "developers.tiktok.com -> your app."},
    "STRIPE_SECRET_KEY": {"integration": "stripe", "group": "Billing", "label": "Stripe secret key",
                          "help": "dashboard.stripe.com -> Developers -> API keys. Use sk_test_... until you go live. "
                                  "A restricted key (rk_...) with write access to Customers, Checkout, Billing portal, "
                                  "Subscriptions, Products and Prices also works."},
    "STRIPE_WEBHOOK_SECRET": {"integration": "stripe", "group": "Billing", "label": "Stripe webhook signing secret",
                              "help": "whsec_... from your webhook endpoint (or `stripe listen` when testing locally). "
                                      "Subscriptions and credits only change on signature-verified events."},
    "TIKTOK_RESEARCH_ACCESS": {"integration": "tiktok_research", "group": "Research", "label": "TikTok Research API token (if approved)",
                               "help": "Only if TikTok granted you Research API access. Otherwise leave empty."},
    "SMTP_HOST": {"integration": "smtp", "group": "Email", "label": "SMTP server", "secret": False,
                  "help": "Your email provider's SMTP host, e.g. smtp.postmarkapp.com, smtp.sendgrid.net, "
                          "email-smtp.eu-west-2.amazonaws.com, smtp.gmail.com. Sends verification and password emails."},
    "SMTP_PORT": {"integration": "smtp", "group": "Email", "label": "SMTP port", "secret": False,
                  "help": "587 (STARTTLS, most providers) or 465 (SSL)."},
    "SMTP_SECURITY": {"integration": "smtp", "group": "Email", "label": "Connection security", "secret": False,
                      "help": "starttls (port 587), ssl (port 465) or none (local test servers only)."},
    "SMTP_USERNAME": {"integration": "smtp", "group": "Email", "label": "SMTP username", "secret": False,
                      "help": "Often your API key name or full email address."},
    "SMTP_PASSWORD": {"integration": "smtp", "group": "Email", "label": "SMTP password / API key",
                      "help": "From your email provider. For Gmail, an App Password (not your Google password)."},
    "SMTP_FROM": {"integration": "smtp", "group": "Email", "label": "From address", "secret": False,
                  "help": "e.g. Mindalgi <no-reply@yourdomain.com>. Must be a sender your provider has verified."},
    "SMTP_REPLY_TO": {"integration": "smtp", "group": "Email", "label": "Reply-To address (optional)", "secret": False,
                      "help": "Where replies go, e.g. your Gmail inbox. Leave empty to send replies to the From address."},
}


# ---------------------------------------------------------------- masking and redaction
_PREFIX_RE = re.compile(r"^((?:sk|rk|pk|whsec|sk-ant|sk-proj|r8|key|xi)[-_](?:(?:test|live|api\d*|admin)[-_])?)",
                        re.IGNORECASE)
_SEEN_SECRETS: set[str] = set()  # values this process has handled, scrubbed from logs and error messages
_SEEN_LOCK = threading.Lock()


def mask(value: str) -> str:
    """Show enough to recognise a key, never enough to use it: `sk-••••••••1234`. Short values show nothing."""
    value = value.strip()
    if len(value) < 12:
        return "••••••••"
    m = _PREFIX_RE.match(value)
    prefix = m.group(1) if m and len(m.group(1)) <= 12 else ""
    return f"{prefix}{'•' * 8}{value[-4:]}"


def _remember(value: str | None) -> None:
    if value and len(value) >= 8:
        with _SEEN_LOCK:
            _SEEN_SECRETS.add(value)


_TOKEN_PATTERNS = [
    re.compile(r"\b(?:sk|rk)[-_](?:ant[-_]|proj[-_]|live[-_]|test[-_])?[A-Za-z0-9_\-]{12,}"),
    re.compile(r"\bwhsec_[A-Za-z0-9]{12,}"),
    re.compile(r"\br8_[A-Za-z0-9]{12,}"),
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-]{12,}"),
    re.compile(r"(?i)((?:api[_-]?key|token|secret|password|passwd|authorization|x-api-key|xi-api-key)[\"']?\s*[:=]\s*[\"']?)"
               r"[^\s\"',&]{6,}"),
]


def redact(text: str | None) -> str:
    """Remove secrets from text bound for logs or API error messages."""
    if not text:
        return text or ""
    out = str(text)
    with _SEEN_LOCK:
        seen = sorted(_SEEN_SECRETS, key=len, reverse=True)
    for v in seen:
        if v in out:
            out = out.replace(v, "[redacted]")
    for pat in _TOKEN_PATTERNS:
        out = pat.sub(lambda m: (m.group(1) if m.lastindex else "") + "[redacted]", out)
    return out


def secret_fields() -> set[str]:
    return {n for n, m in KNOWN_CREDENTIALS.items() if m.get("secret", True)}


# ---------------------------------------------------------------- integration on/off + last test result
def integration_state(db: Session) -> dict:
    row = db.get(AppSetting, "integrations")
    return dict(row.value) if row and isinstance(row.value, dict) else {}


def save_integration_state(db: Session, state: dict) -> None:
    row = db.get(AppSetting, "integrations")
    if row is None:
        db.add(AppSetting(key="integrations", value=state))
    else:
        row.value = dict(state)  # new object so the JSON change is saved


def integration_enabled(db: Session, integration: str | None) -> bool:
    if not integration:
        return True
    return integration_state(db).get(integration, {}).get("enabled", True)


@lru_cache
def _fernet() -> Fernet:
    s = get_settings()
    key = s.mindalgi_master_key or s.viralmind_master_key
    if not key:
        key_file = DATA_DIR / ".master_key"
        if key_file.exists():
            key = key_file.read_text().strip()
        else:
            key = Fernet.generate_key().decode()
            key_file.write_text(key)
            try:
                os.chmod(key_file, 0o600)
            except OSError:
                pass
    return Fernet(key.encode() if isinstance(key, str) else key)


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken as e:  # master key changed
        raise RuntimeError("Could not decrypt stored secret: master key mismatch") from e


def set_secret(db: Session, name: str, value: str) -> Credential:
    value = value.strip()
    if not value:
        raise ValueError("empty secret")
    is_secret = KNOWN_CREDENTIALS.get(name, {}).get("secret", True)
    if is_secret:
        _remember(value)
    cred = db.query(Credential).filter_by(name=name).one_or_none()
    hint = mask(value) if is_secret else value[:40]
    rotated = cred is not None
    if cred:
        cred.encrypted_value = encrypt(value)
        cred.hint = hint
    else:
        cred = Credential(name=name, encrypted_value=encrypt(value), hint=hint)
        db.add(cred)
    integ = KNOWN_CREDENTIALS.get(name, {}).get("integration")
    if integ:  # a new value hasn't been tested yet
        st = integration_state(db)
        st.setdefault(integ, {}).pop("last_test", None)
        save_integration_state(db, st)
    audit(db, "credential.rotate" if rotated else "credential.set", "credential", name)  # never the value
    db.commit()
    return cred


def delete_secret(db: Session, name: str) -> bool:
    cred = db.query(Credential).filter_by(name=name).one_or_none()
    if not cred:
        return False
    db.delete(cred)
    audit(db, "credential.delete", "credential", name)
    db.commit()
    return True


def get_secret(db: Session, name: str, *, ignore_disabled: bool = False) -> str | None:
    """Server-side only. Vault first (set by an admin), then environment variable. None while the admin has
    switched the integration off. Never put the result in a response, a log line or the frontend."""
    if not ignore_disabled and not integration_enabled(db, KNOWN_CREDENTIALS.get(name, {}).get("integration")):
        return None
    cred = db.query(Credential).filter_by(name=name).one_or_none()
    if cred:
        v = decrypt(cred.encrypted_value)
    else:
        v = os.environ.get(name)
        v = v.strip() if v else None
    if v and KNOWN_CREDENTIALS.get(name, {}).get("secret", True):
        _remember(v)
    return v


def _hint(name: str, c: Credential | None) -> str | None:
    if c is not None:
        if c.hint and "•" in c.hint or not KNOWN_CREDENTIALS.get(name, {}).get("secret", True):
            return c.hint
        return "••••••••" + (c.hint[-4:] if c.hint and len(c.hint) == 4 else "")  # saved before masking existed
    v = os.environ.get(name)
    if not v:
        return None
    return mask(v) if KNOWN_CREDENTIALS.get(name, {}).get("secret", True) else v.strip()[:40]


def secret_status(db: Session) -> list[dict]:
    """What is configured, as masked hints only. The full value never leaves the server."""
    stored = {c.name: c for c in db.query(Credential).all()}
    out = []
    for name, meta in KNOWN_CREDENTIALS.items():
        c = stored.get(name)
        source = "vault" if c else ("env" if os.environ.get(name) else None)
        out.append({"name": name, **meta, "secret": meta.get("secret", True), "configured": source is not None,
                    "source": source, "hint": _hint(name, c),
                    "updated_at": c.updated_at.isoformat() if c else None})
    return out


def audit(db: Session, action: str, entity: str | None = None, entity_id=None,
          details: dict | None = None, actor: str = "user") -> None:
    if actor == "user":  # who is acting in this request ("user:12", "admin:3"); set by deps.current_user
        actor = db.info.get("actor", "system")
    db.add(AuditLog(action=action, entity=entity, entity_id=str(entity_id) if entity_id is not None else None,
                    details=details, actor=actor))


def require_access(request: Request, authorization: str | None = Header(default=None)) -> None:
    """If APP_ACCESS_TOKEN is configured, require it as a Bearer token (or ?token= for media)."""
    expected = get_settings().app_access_token
    if not expected:
        return
    supplied = None
    if authorization and authorization.lower().startswith("bearer "):
        supplied = authorization[7:]
    supplied = supplied or request.query_params.get("token")
    if not supplied or not _secrets.compare_digest(supplied, expected):
        raise HTTPException(status_code=401, detail="Invalid or missing access token")
