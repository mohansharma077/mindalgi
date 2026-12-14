"""Transactional email (verification, password reset, password-changed notices) over the admin's SMTP server.

Real delivery only: if SMTP isn't configured, sending raises EmailNotConfigured and callers say so. Nothing is
pretended to have been sent. Credentials come from the vault (Admin → Integrations → Email) or environment.
"""
from __future__ import annotations

import logging
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, make_msgid, parseaddr

from sqlalchemy.orm import Session

from ..config import get_settings
from ..security import audit, get_secret, integration_enabled, redact

log = logging.getLogger("mindalgi.email")

# Tests install a callable(msg: EmailMessage) here to capture mail instead of opening a connection.
_transport_override = None


class EmailNotConfigured(Exception):
    pass


class EmailSendError(Exception):
    pass


def smtp_config(db: Session) -> dict | None:
    if not integration_enabled(db, "smtp"):
        return None
    host = get_secret(db, "SMTP_HOST")
    sender = get_secret(db, "SMTP_FROM")
    if not host or not sender:
        return None
    security = (get_secret(db, "SMTP_SECURITY") or "starttls").strip().lower()
    port = get_secret(db, "SMTP_PORT")
    return {"host": host.strip(), "port": int(port) if port and port.strip().isdigit() else (465 if security == "ssl" else 587),
            "security": security if security in ("starttls", "ssl", "none") else "starttls",
            "username": get_secret(db, "SMTP_USERNAME"), "password": get_secret(db, "SMTP_PASSWORD"),
            "from": sender.strip(), "reply_to": (get_secret(db, "SMTP_REPLY_TO") or "").strip() or None}


def is_configured(db: Session) -> bool:
    return _transport_override is not None or smtp_config(db) is not None


def _connect(cfg: dict, timeout: float = 20) -> smtplib.SMTP:
    ctx = ssl.create_default_context()
    if cfg["security"] == "ssl":
        conn: smtplib.SMTP = smtplib.SMTP_SSL(cfg["host"], cfg["port"], timeout=timeout, context=ctx)
    else:
        conn = smtplib.SMTP(cfg["host"], cfg["port"], timeout=timeout)
        conn.ehlo()
        if cfg["security"] == "starttls":
            conn.starttls(context=ctx)
            conn.ehlo()
    if cfg.get("username") and cfg.get("password"):
        conn.login(cfg["username"], cfg["password"])
    return conn


def _gmail_hints(cfg: dict) -> list[str]:
    """Common Gmail mistakes, worked out without revealing the password."""
    if "gmail.com" not in cfg["host"] and "googlemail.com" not in cfg["host"]:
        return []
    hints = []
    if "@" not in (cfg.get("username") or ""):
        hints.append("for Gmail the username is your full address, e.g. name@gmail.com")
    if len((cfg.get("password") or "").replace(" ", "")) != 16:
        hints.append("Gmail needs a 16-letter App Password from myaccount.google.com/apppasswords, "
                     "not your normal Google password")
    return hints


# Free mailbox domains: only the provider's own SMTP server may send as them. Services like Resend, SES,
# Postmark or SendGrid require a domain you own and have verified with them.
_FREE_MAIL = {
    "gmail.com": ("gmail.com", "google"), "googlemail.com": ("gmail.com", "google"),
    "outlook.com": ("office365", "outlook"), "hotmail.com": ("office365", "outlook"), "live.com": ("office365", "outlook"),
    "yahoo.com": ("yahoo",), "icloud.com": ("mail.me.com", "icloud"), "aol.com": ("aol",),
    "proton.me": ("proton",), "protonmail.com": ("proton",),
}


def _sender_domain_problem(cfg: dict) -> str | None:
    addr = parseaddr(cfg["from"])[1].lower()
    domain = addr.rpartition("@")[2]
    hosts = _FREE_MAIL.get(domain)
    if not hosts or any(h in cfg["host"].lower() for h in hosts):
        return None
    return (f"the From address is a {domain} address, and {cfg['host']} only sends from a domain you own and have "
            f"verified with it. Use an address on your own domain (e.g. no-reply@yourdomain.com), or send through "
            f"{domain}'s own server instead.")


def _resend_domain_problem(cfg: dict) -> str | None:
    """Resend accepts the SMTP sign-in but rejects each message until the From domain is fully verified, so ask
    its API (with the same key) what state the domain is in. Keys limited to sending can't read this: skip then."""
    if "resend.com" not in cfg["host"].lower() or not cfg.get("password"):
        return None
    domain = parseaddr(cfg["from"])[1].rpartition("@")[2].lower()
    try:
        import httpx

        r = httpx.get("https://api.resend.com/domains", headers={"Authorization": f"Bearer {cfg['password']}"},
                      timeout=15)
        if r.status_code != 200:
            return None
        match = next((d for d in r.json().get("data", []) if d.get("name", "").lower() == domain), None)
        if match is None:
            return f"{domain} isn't added to this Resend account (Resend → Domains), or the key belongs to another team."
        if match.get("status") == "verified":
            return None
        detail = httpx.get(f"https://api.resend.com/domains/{match['id']}",
                           headers={"Authorization": f"Bearer {cfg['password']}"}, timeout=15).json()
        pending = [f"{x.get('type')} {x.get('name')}" for x in detail.get("records", [])
                   if x.get("status") != "verified" and x.get("record") != "Receiving"]
        if not pending:
            return None  # only the optional receiving (MX) record is waiting; sending works
        return (f"Resend hasn't verified {domain} yet (status: {match.get('status')}); still pending: "
                f"{', '.join(pending)}. Check those DNS records, then press Verify in Resend → Domains.")
    except Exception:
        return None  # the check is advisory; never block on it


def check_connection(db: Session) -> str:
    """Connect and authenticate without sending anything. Raises EmailSendError with the server's reason."""
    cfg = smtp_config(db)
    if cfg is None:
        raise EmailNotConfigured("Set the SMTP server and From address first")
    try:
        conn = _connect(cfg, timeout=15)
        conn.noop()
        conn.quit()
    except (smtplib.SMTPException, OSError, ValueError) as e:
        reason = redact(f"{type(e).__name__}: {e}")
        if isinstance(e, (smtplib.SMTPAuthenticationError, smtplib.SMTPServerDisconnected)) and cfg.get("username"):
            reason += ". The server refused the sign-in: check the username and password"
            hints = _gmail_hints(cfg)
            if hints:
                reason += " (" + "; ".join(hints) + ")"
        raise EmailSendError(reason) from e
    problem = _sender_domain_problem(cfg) or _resend_domain_problem(cfg)
    if problem:
        raise EmailSendError(f"Connected and signed in to {cfg['host']}, but emails would still fail: {problem}")
    auth = "and signed in" if cfg.get("username") and cfg.get("password") else "(no username/password set, so no sign-in tried)"
    return f"Connected to {cfg['host']}:{cfg['port']} ({cfg['security']}) {auth}"


def send(db: Session, to: str, subject: str, text: str, *, purpose: str, html: str | None = None) -> None:
    """Send one message. Raises EmailNotConfigured / EmailSendError; never logs the body (it holds links)."""
    cfg = smtp_config(db)
    if cfg is None and _transport_override is None:
        raise EmailNotConfigured("Email isn't set up on this server yet")
    msg = EmailMessage()
    sender = cfg["from"] if cfg else "Mindalgi <no-reply@mindalgi.test>"
    name, addr = parseaddr(sender)
    msg["From"] = formataddr((name or get_settings().app_name, addr))
    msg["To"] = to
    msg["Subject"] = subject
    if cfg and cfg.get("reply_to"):
        msg["Reply-To"] = cfg["reply_to"]
    msg["Message-ID"] = make_msgid(domain=(addr.split("@")[-1] if "@" in addr else None))
    msg.set_content(text)
    if html:
        msg.add_alternative(html, subtype="html")
    try:
        if _transport_override is not None:
            _transport_override(msg)
        else:
            conn = _connect(cfg)
            conn.send_message(msg)
            conn.quit()
    except (smtplib.SMTPException, OSError, ValueError) as e:
        log.warning("Email (%s) to user address failed: %s", purpose, redact(str(e)))
        raise EmailSendError("We couldn't send the email right now. Please try again shortly.") from e
    audit(db, "email.sent", "email", purpose, {"to_domain": to.split("@")[-1]})
    db.commit()
    log.info("Email sent (%s)", purpose)


# ---------------------------------------------------------------- the messages
def _link(path: str, token: str) -> str:
    # The token travels in the #fragment: browsers never send it to any server (not in access logs or
    # Referer headers). The page reads it and posts it to the API.
    return f"{get_settings().frontend_origin.rstrip('/')}{path}#token={token}"


def send_verification(db: Session, to: str, name: str, token: str) -> None:
    hours = get_settings().verify_token_hours
    link = _link("/verify-email", token)
    send(db, to, "Confirm your email for Mindalgi",
         f"Hi{(' ' + name) if name else ''},\n\nConfirm this is your email address to finish creating your "
         f"Mindalgi account:\n\n{link}\n\nThe link works once and expires in {hours} hours. If you didn't sign up, "
         "ignore this email and no account will be activated.\n", purpose="verify_email")


def send_password_reset(db: Session, to: str, name: str, token: str) -> None:
    mins = get_settings().reset_token_minutes
    link = _link("/reset-password", token)
    send(db, to, "Reset your Mindalgi password",
         f"Hi{(' ' + name) if name else ''},\n\nSomeone (hopefully you) asked to reset your Mindalgi password. "
         f"Choose a new one here:\n\n{link}\n\nThe link works once and expires in {mins} minutes. If you didn't ask, "
         "ignore this email: your password stays the same.\n", purpose="reset_password")


def send_password_changed(db: Session, to: str, name: str) -> None:
    send(db, to, "Your Mindalgi password was changed",
         f"Hi{(' ' + name) if name else ''},\n\nThe password for your Mindalgi account was just changed and every "
         "device was signed out. If this was you, there's nothing to do.\n\nIf it wasn't you, reset your password "
         f"now at {get_settings().frontend_origin.rstrip('/')}/forgot-password and contact support.\n",
         purpose="password_changed")
