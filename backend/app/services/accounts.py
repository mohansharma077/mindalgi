"""User accounts, sign-in sessions, workspaces and team invites."""
from __future__ import annotations

import base64
import logging
import hashlib
import hmac
import re
import secrets
from datetime import timedelta

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import (AppSetting, AuthSession, AuthToken, CreditEntry, Invite, Membership, Subscription, User,
                      Workspace, WorkspaceSetting, utcnow)
from ..security import audit
from . import credits
from .app_settings import PLATFORM_KEYS, get_setting

log = logging.getLogger("viralmind.accounts")

SESSION_DAYS = 30
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_FAILED = 8
LOCK_MINUTES = 15


class AuthError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


# ---------------------------------------------------------------- passwords
# Argon2id when the argon2-cffi package is installed; otherwise scrypt at OWASP's recommended cost
# (N=2^17, r=8, p=1: ~128 MiB, ~0.5 s). Hashes made with weaker settings are upgraded at the next sign-in.
try:
    from argon2 import PasswordHasher
    from argon2 import exceptions as _argon2_exc

    _ARGON2: PasswordHasher | None = PasswordHasher()  # Argon2id, library defaults (RFC 9106 low-memory profile)
except ImportError:  # pragma: no cover - depends on the environment
    _ARGON2 = None
_N, _R, _P = 2 ** 17, 8, 1
_MAXMEM = 256 * 1024 * 1024


def hash_password(pw: str) -> str:
    if _ARGON2 is not None:
        return _ARGON2.hash(pw)
    salt = secrets.token_bytes(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=_N, r=_R, p=_P, maxmem=_MAXMEM, dklen=32)
    b = lambda x: base64.b64encode(x).decode()  # noqa: E731
    return f"scrypt${_N}${_R}${_P}${b(salt)}${b(h)}"


def verify_password(pw: str, stored: str) -> bool:
    try:
        if stored.startswith("$argon2"):
            if _ARGON2 is None:
                log.error("An Argon2 password hash exists but argon2-cffi isn't installed")
                return False
            try:
                return _ARGON2.verify(stored, pw)
            except _argon2_exc.VerificationError:
                return False
        _, n, r, p, salt, h = stored.split("$")
        got = hashlib.scrypt(pw.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p),
                             maxmem=_MAXMEM, dklen=32)
        return hmac.compare_digest(got, base64.b64decode(h))
    except (ValueError, TypeError):
        return False


def needs_rehash(stored: str) -> bool:
    if _ARGON2 is not None:
        return not stored.startswith("$argon2") or _ARGON2.check_needs_rehash(stored)
    try:
        _, n, r, p, *_ = stored.split("$")
        return (int(n), int(r), int(p)) < (_N, _R, _P)
    except ValueError:
        return True


def check_password_strength(pw: str, email: str = "") -> None:
    if len(pw) < 10:
        raise AuthError("Use at least 10 characters for your password")
    if pw.lower() in (email.lower(), email.split("@")[0].lower()):
        raise AuthError("Your password can't be your email address")


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# ---------------------------------------------------------------- sessions
def create_session(db: Session, user: User, ip: str | None, ua: str | None) -> str:
    token = secrets.token_urlsafe(32)
    db.add(AuthSession(token_hash=token_hash(token), user_id=user.id, ip=ip, user_agent=(ua or "")[:300],
                       expires_at=utcnow() + timedelta(days=SESSION_DAYS)))
    user.last_login_at = utcnow()
    db.commit()
    return token


def session_user(db: Session, token: str | None) -> tuple[AuthSession, User] | None:
    if not token:
        return None
    s = db.query(AuthSession).filter_by(token_hash=token_hash(token)).one_or_none()
    if s is None or s.expires_at <= utcnow():
        return None
    user = db.get(User, s.user_id)
    if user is None or not user.is_active:
        return None
    if (utcnow() - s.last_seen_at).total_seconds() > 600:
        s.last_seen_at = utcnow()
        s.expires_at = utcnow() + timedelta(days=SESSION_DAYS)  # sliding expiry
        db.commit()
    return s, user


def end_session(db: Session, token: str | None) -> None:
    if token:
        db.query(AuthSession).filter_by(token_hash=token_hash(token)).delete()
        db.commit()


# ---------------------------------------------------------------- sign-up / sign-in
def normalise_email(email: str) -> str:
    email = (email or "").strip().lower()
    if not EMAIL_RE.match(email) or len(email) > 254:
        raise AuthError("Enter a valid email address")
    return email


DUPLICATE_EMAIL = "An account with this email already exists. Sign in instead."


def signup(db: Session, *, email: str, password: str, name: str = "", workspace_name: str | None = None,
           invite_token: str | None = None) -> User:
    """Create the user, their workspace (or invite membership), Free subscription and starting credits in ONE
    transaction: either everything is saved or nothing is, so a failure never leaves a half-made account."""
    email = normalise_email(email)
    name = (name or "").strip()
    if len(name) > 120:
        raise AuthError("Your name can be at most 120 characters")
    if workspace_name is not None and len(workspace_name.strip()) > 120:
        raise AuthError("The studio name can be at most 120 characters")
    check_password_strength(password, email)
    first = db.query(User).count() == 0
    invite = _valid_invite(db, invite_token) if invite_token else None
    if not invite and not get_setting(db, "billing").get("public_signup", True):
        raise AuthError("Sign-ups are closed. Ask a workspace owner for an invite.", 403)
    if db.query(User).filter_by(email=email).first():
        raise AuthError(DUPLICATE_EMAIL, 409)
    try:
        # Public registration ALWAYS creates a standard USER. Admins are made with `python -m app.manage`
        # or by an existing admin in the dashboard (both audited); no request field can set the role.
        user = User(email=email, name=name, password_hash=hash_password(password), role="USER",
                    email_verified_at=None)  # must prove they own the address before signing in
        user.set_role("USER")
        db.add(user)
        db.flush()  # the unique email index is checked here
        if invite:
            _accept(db, invite, user)
            ws_id = invite.workspace_id
        else:
            ws = create_workspace(db, user, (workspace_name or "").strip() or (f"{name}'s studio" if name else "My studio"),
                                  commit=False)
            ws_id = ws.id
        audit(db, "auth.signup", "user", user.id, {"first_user": first, "workspace_id": ws_id, "invited": bool(invite)})
        db.commit()
    except IntegrityError as e:
        db.rollback()
        if db.query(User).filter_by(email=email).first():  # someone registered this email a moment ago
            raise AuthError(DUPLICATE_EMAIL, 409) from e
        log.exception("Sign-up failed on a database constraint for a new account")
        raise
    except Exception:
        db.rollback()  # nothing from this sign-up is kept
        raise
    log.info("New account %s created (workspace %s, first user: %s, invited: %s)", user.id, ws_id, first, bool(invite))
    return user


NO_ACCOUNT = "No account found with this email. Please create an account."
WRONG_PASSWORD = "The password is incorrect."
UNVERIFIED = "Please verify your email before logging in."


class LoginError(AuthError):
    def __init__(self, message: str, status: int, code: str):
        super().__init__(message, status)
        self.code = code


_DUMMY_HASH: str | None = None


def _equalise_timing(password: str) -> None:
    """Spend the same time as a real password check, so response time doesn't hint at anything."""
    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        _DUMMY_HASH = hash_password(secrets.token_urlsafe(16))
    verify_password(password, _DUMMY_HASH)


def login(db: Session, email: str, password: str) -> User:
    """Order: account exists → not locked → password → active → verified. The verification state is only
    revealed to someone who knows the password."""
    email = (email or "").strip().lower()
    user = db.query(User).filter(User.email == email, User.deleted_at.is_(None)).one_or_none()
    now = utcnow()
    if user is None:
        _equalise_timing(password)
        raise LoginError(NO_ACCOUNT, 404, "no_account")
    if user.locked_until and user.locked_until > now:
        raise LoginError("Too many failed attempts. Try again in a few minutes, or reset your password.", 429, "locked")
    if not verify_password(password, user.password_hash):
        user.failed_logins = (user.failed_logins or 0) + 1
        if user.failed_logins >= MAX_FAILED:
            user.locked_until, user.failed_logins = now + timedelta(minutes=LOCK_MINUTES), 0
            audit(db, "auth.locked", "user", user.id, actor="system")
        db.commit()
        raise LoginError(WRONG_PASSWORD, 401, "wrong_password")
    if not user.is_active:
        raise LoginError("This account is suspended. Contact support.", 403, "suspended")
    if not user.email_verified:
        raise LoginError(UNVERIFIED, 403, "email_unverified")
    user.failed_logins, user.locked_until = 0, None
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    db.commit()
    return user


def change_password(db: Session, user: User, current: str, new: str) -> None:
    if not verify_password(current, user.password_hash):
        raise AuthError("Current password is incorrect", 401)
    check_password_strength(new, user.email)
    user.password_hash = hash_password(new)
    db.query(AuthSession).filter_by(user_id=user.id).delete()  # sign out everywhere
    _invalidate_tokens(db, user.id, "reset_password")
    audit(db, "auth.password_changed", "user", user.id)
    db.commit()
    _notify_password_changed(db, user)


# ---------------------------------------------------------------- workspaces
def create_workspace(db: Session, owner: User, name: str, *, commit: bool = True) -> Workspace:
    """Workspace + owner membership + Free subscription. Free credits are granted on first use of the wallet
    (billing.ensure_credit_cycle), so the plan and balance are always initialised from one place."""
    ws = Workspace(name=name.strip()[:120] or "My studio", owner_id=owner.id)
    db.add(ws)
    db.flush()
    db.add(Membership(workspace_id=ws.id, user_id=owner.id, role="owner"))
    db.add(Subscription(workspace_id=ws.id, plan_code="free", status="free"))
    owner.active_workspace_id = ws.id
    if commit:
        db.commit()
    else:
        db.flush()
    return ws


def is_first_owned(db: Session, ws_id: int) -> bool:
    """Free-plan credits go to each user's first workspace only (extra workspaces need a plan or packs)."""
    ws = db.get(Workspace, ws_id)
    if ws is None:
        return False
    first = db.query(Workspace.id).filter_by(owner_id=ws.owner_id).order_by(Workspace.id).first()
    return bool(first and first[0] == ws_id)


def adopt_existing_data(db: Session, ws_id: int, *, commit: bool = True) -> None:
    """The first account takes over everything created before accounts existed."""
    from ..db import TENANT_TABLES

    for t in TENANT_TABLES:
        db.execute(text(f"UPDATE {t} SET workspace_id = :w WHERE workspace_id IS NULL"), {"w": ws_id})
    legacy = db.query(CreditEntry).filter(CreditEntry.workspace_id.is_(None)).all()
    bal = round(sum(e.delta for e in legacy), 2)
    for e in legacy:
        e.workspace_id = ws_id
    db.flush()
    if bal > 0:
        from ..services.billing import add_month

        now = utcnow()
        credits.grant(db, ws_id, bal, source="legacy", kind="legacy",
                      description="Credits carried over from the single-user studio",
                      expires_at=add_month(now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)),
                      grant_key=f"legacy:{ws_id}", commit=False)
    for row in db.query(AppSetting).all():  # personal preferences move into the workspace
        if row.key not in PLATFORM_KEYS and row.key != "credits":
            db.add(WorkspaceSetting(workspace_id=ws_id, key=row.key, value=row.value))
            db.delete(row)
    audit(db, "workspace.adopted_legacy_data", "workspace", ws_id, {"legacy_credits": bal})
    if commit:
        db.commit()


def memberships(db: Session, user: User) -> list[dict]:
    rows = db.query(Membership, Workspace).join(Workspace, Workspace.id == Membership.workspace_id) \
        .filter(Membership.user_id == user.id).order_by(Workspace.id).all()
    return [{"id": w.id, "name": w.name, "role": m.role, "active": w.is_active} for m, w in rows]


def role_in(db: Session, user: User, ws_id: int) -> str | None:
    m = db.query(Membership).filter_by(user_id=user.id, workspace_id=ws_id).one_or_none()
    return m.role if m else None


# ---------------------------------------------------------------- invites & team
def _valid_invite(db: Session, token: str) -> Invite:
    inv = db.query(Invite).filter_by(token_hash=token_hash(token)).one_or_none()
    if inv is None or inv.revoked or inv.accepted_at or inv.expires_at <= utcnow():
        raise AuthError("This invite link is invalid or has expired", 404)
    return inv


def seats_in_use(db: Session, ws_id: int) -> int:
    members = db.query(Membership).filter_by(workspace_id=ws_id).count()
    pending = db.query(Invite).filter(Invite.workspace_id == ws_id, Invite.accepted_at.is_(None),
                                      Invite.revoked.is_(False), Invite.expires_at > utcnow()).count()
    return members + pending


def create_invite(db: Session, ws_id: int, by: User, email: str, role: str) -> str:
    from .billing import effective_plan

    email = normalise_email(email)
    if role not in ("admin", "editor", "viewer"):
        raise AuthError("Role must be admin, editor or viewer")
    plan = effective_plan(db, ws_id)
    if seats_in_use(db, ws_id) >= plan.seats:
        raise AuthError(f"Your {plan.name} plan includes {plan.seats} seat(s). Upgrade to add more people.", 403)
    existing = db.query(User).filter_by(email=email).first()
    if existing and role_in(db, existing, ws_id):
        raise AuthError("That person is already in this workspace", 409)
    token = secrets.token_urlsafe(24)
    db.add(Invite(workspace_id=ws_id, email=email, role=role, token_hash=token_hash(token), created_by=by.id,
                  expires_at=utcnow() + timedelta(days=7)))
    audit(db, "team.invite", "workspace", ws_id, {"email": email, "role": role})
    db.commit()
    return token


def invite_info(db: Session, token: str) -> dict:
    inv = _valid_invite(db, token)
    ws = db.get(Workspace, inv.workspace_id)
    return {"workspace": ws.name if ws else "", "email": inv.email, "role": inv.role,
            "has_account": bool(db.query(User).filter_by(email=inv.email).first())}


def accept_invite(db: Session, token: str, user: User) -> int:
    inv = _valid_invite(db, token)
    _accept(db, inv, user)
    db.commit()
    return inv.workspace_id


def _accept(db: Session, inv: Invite, user: User) -> None:
    if inv.email != user.email:
        raise AuthError(f"This invite was sent to {inv.email}. Sign in with that email to accept it.", 403)
    if not role_in(db, user, inv.workspace_id):
        from .billing import effective_plan

        plan = effective_plan(db, inv.workspace_id)
        if db.query(Membership).filter_by(workspace_id=inv.workspace_id).count() >= plan.seats:
            raise AuthError("This workspace has no free seats left on its plan", 403)
        db.add(Membership(workspace_id=inv.workspace_id, user_id=user.id, role=inv.role))
    inv.accepted_at = utcnow()
    user.active_workspace_id = inv.workspace_id
    audit(db, "team.invite_accepted", "workspace", inv.workspace_id, {"user_id": user.id})


# ---------------------------------------------------------------- platform roles (controlled)
def set_platform_role(db: Session, target: User, role: str, *, actor: str) -> None:
    """The only way a role changes. Never reachable from public endpoints; always audited.
    Refuses to remove the last active ADMIN, so the platform can't be locked out."""
    role = (role or "").upper()
    if role not in ("ADMIN", "USER"):
        raise AuthError("Role must be ADMIN or USER")
    if target.role == role:
        return
    if target.role == "ADMIN" and role != "ADMIN":
        others = db.query(User).filter(User.role == "ADMIN", User.is_active.is_(True), User.id != target.id).count()
        if others == 0:
            raise AuthError("That is the last active admin. Make someone else an admin first.", 409)
    old = target.role
    target.set_role(role)
    audit(db, "admin.role_change", "user", target.id, {"from": old, "to": role}, actor=actor)
    log.warning("Platform role of user %s changed %s -> %s by %s", target.id, old, role, actor)
    db.commit()


def create_account(db: Session, *, email: str, password: str, name: str = "", role: str = "USER",
                   workspace_name: str | None = None, actor: str, verified: bool = False) -> User:
    """Controlled account creation (admin dashboard / CLI): bypasses the public sign-up switch, can create an
    ADMIN, and is audited with who did it."""
    email_n = normalise_email(email)
    if db.query(User).filter_by(email=email_n).first():
        raise AuthError(DUPLICATE_EMAIL, 409)
    check_password_strength(password, email_n)
    try:
        user = User(email=email_n, name=(name or "").strip()[:120], password_hash=hash_password(password),
                    email_verified_at=utcnow() if verified else None)
        user.set_role("USER")
        db.add(user)
        db.flush()
        create_workspace(db, user, (workspace_name or "").strip() or
                         (f"{user.name}'s studio" if user.name else "My studio"), commit=False)
        audit(db, "admin.user_create", "user", user.id, {"role": role.upper()}, actor=actor)
        db.commit()
    except IntegrityError as e:
        db.rollback()
        raise AuthError(DUPLICATE_EMAIL, 409) from e
    except Exception:
        db.rollback()
        raise
    if role.upper() == "ADMIN":
        set_platform_role(db, user, "ADMIN", actor=actor)
    return user



# ---------------------------------------------------------------- one-time email links
PURPOSES = ("verify_email", "reset_password")


def _invalidate_tokens(db: Session, user_id: int, purpose: str) -> None:
    db.query(AuthToken).filter(AuthToken.user_id == user_id, AuthToken.purpose == purpose,
                               AuthToken.used_at.is_(None)).update({"used_at": utcnow()})


def issue_token(db: Session, user: User, purpose: str, ip: str | None = None) -> str:
    """A new random token (256 bits). Earlier unused tokens for the same purpose stop working. Only the
    SHA-256 is stored, so a database leak doesn't hand out working links."""
    assert purpose in PURPOSES
    _invalidate_tokens(db, user.id, purpose)
    cfg = get_settings()
    life = timedelta(hours=cfg.verify_token_hours) if purpose == "verify_email" else timedelta(minutes=cfg.reset_token_minutes)
    token = secrets.token_urlsafe(32)
    db.add(AuthToken(user_id=user.id, purpose=purpose, token_hash=token_hash(token), email=user.email,
                     expires_at=utcnow() + life, ip=(ip or "")[:64]))
    db.commit()
    return token


def check_token(db: Session, token: str, purpose: str) -> tuple[AuthToken, User]:
    """Valid = exists, right purpose, unused, unexpired, and the account (with the same email) still active."""
    row = db.query(AuthToken).filter_by(token_hash=token_hash(token or ""), purpose=purpose).one_or_none() \
        if token and len(token) <= 200 else None
    if row is None:
        raise LoginError("This link isn't valid. Request a new one.", 400, "invalid_token")
    if row.used_at is not None:
        raise LoginError("This link has already been used. Request a new one if you still need it.", 400, "used_token")
    if row.expires_at <= utcnow():
        raise LoginError("This link has expired. Request a new one.", 400, "expired_token")
    user = db.get(User, row.user_id)
    if user is None or user.deleted_at or not user.is_active or user.email != row.email:
        raise LoginError("This link isn't valid. Request a new one.", 400, "invalid_token")
    return row, user


def send_verification(db: Session, user: User, ip: str | None = None) -> None:
    from . import email as mail

    token = issue_token(db, user, "verify_email", ip)
    mail.send_verification(db, user.email, user.name, token)


def verify_email(db: Session, token: str) -> User:
    row, user = check_token(db, token, "verify_email")
    row.used_at = utcnow()
    if not user.email_verified:
        user.email_verified_at = utcnow()
        audit(db, "auth.email_verified", "user", user.id, actor=f"user:{user.id}")
    db.commit()
    log.info("Account %s verified its email", user.id)
    return user


def mark_verified(db: Session, user: User, *, actor: str) -> None:
    """An admin vouches for the address (e.g. while email isn't set up yet). Audited."""
    if user.email_verified:
        return
    user.email_verified_at = utcnow()
    _invalidate_tokens(db, user.id, "verify_email")
    audit(db, "admin.email_verified", "user", user.id, actor=actor)
    db.commit()


def request_password_reset(db: Session, email: str, ip: str | None = None) -> None:
    """Sends a reset link if (and only if) there's an active account. Callers always reply the same way."""
    from . import email as mail

    try:
        email = normalise_email(email)
    except AuthError:
        return
    user = db.query(User).filter(User.email == email, User.deleted_at.is_(None)).one_or_none()
    if user is None or not user.is_active:
        log.info("Password reset requested for an address with no active account")
        return
    token = issue_token(db, user, "reset_password", ip)
    audit(db, "auth.reset_requested", "user", user.id, actor="system")
    db.commit()
    try:
        mail.send_password_reset(db, user.email, user.name, token)
    except (mail.EmailNotConfigured, mail.EmailSendError) as e:
        log.error("Password reset email for account %s not sent: %s", user.id, e)


def reset_password(db: Session, token: str, new_password: str) -> User:
    row, user = check_token(db, token, "reset_password")
    check_password_strength(new_password, user.email)
    user.password_hash = hash_password(new_password)
    row.used_at = utcnow()
    _invalidate_tokens(db, user.id, "reset_password")
    user.failed_logins, user.locked_until = 0, None
    if not user.email_verified:  # opening the emailed link proves they own the address
        user.email_verified_at = utcnow()
    db.query(AuthSession).filter_by(user_id=user.id).delete()  # every device signs in again
    audit(db, "auth.password_reset", "user", user.id, actor=f"user:{user.id}")
    db.commit()
    _notify_password_changed(db, user)
    return user


def _notify_password_changed(db: Session, user: User) -> None:
    from . import email as mail

    try:
        mail.send_password_changed(db, user.email, user.name)
    except (mail.EmailNotConfigured, mail.EmailSendError) as e:
        log.warning("Password-changed notice for account %s not sent: %s", user.id, e)
