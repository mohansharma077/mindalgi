"""A person's own data: download a copy of it (export) and delete their account (erasure).

Export: everything Mindalgi holds about the person and the workspaces they own, as JSON. Secrets are left out
(password hash, session and link token hashes, TikTok access tokens, OAuth state).

Delete: the account is closed and its personal details removed. Workspaces the person owns are emptied: studio
content, TikTok connection (tokens are revoked with TikTok) and media files are deleted. Kept, because the law
or security needs them: payment and credit records (accounting) and the audit log (security), tied to an
anonymous account id. Refused while it would hurt someone else or keep charging them:
- the last active admin;
- an owned workspace with a live paid subscription (cancel it first);
- an owned workspace that other people are members of (remove them or hand it over first).
"""
from __future__ import annotations

import logging
import secrets
from pathlib import Path

from sqlalchemy.orm import Session

from ..config import get_settings
from .. import tenancy
from ..models import (AuditLog, AuthSession, AuthToken, Base, CreditEntry, Invite, Membership, OAuthState,
                      Payment, Subscription, TenantMixin, TikTokAccount, User, Workspace, utcnow)
from ..security import audit
from . import accounts, billing

log = logging.getLogger(__name__)

EXPORT_VERSION = 1
# Never exported: credentials and login secrets.
_SKIP_MODELS = {OAuthState}
_SKIP_COLUMNS = {"password_hash", "token_hash", "access_token_enc", "refresh_token_enc", "_legacy_is_admin"}
# Kept on deletion (accounting and security); everything else in an owned workspace is deleted.
_KEEP_ON_DELETE = {AuditLog}


class AccountError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _tenant_models() -> list[type]:
    return sorted((m.class_ for m in Base.registry.mappers if issubclass(m.class_, TenantMixin)),
                  key=lambda c: c.__tablename__)


def _row(obj) -> dict:
    out = {}
    for col in obj.__table__.columns:
        if col.key in _SKIP_COLUMNS or col.name in _SKIP_COLUMNS:
            continue
        v = getattr(obj, col.key if hasattr(obj, col.key) else col.name, None)
        out[col.name] = v.isoformat() if hasattr(v, "isoformat") else v
    return out


def _owned(db: Session, user: User) -> list[Workspace]:
    return db.query(Workspace).filter_by(owner_id=user.id).order_by(Workspace.id).all()


# ---------------------------------------------------------------- export
def export(db: Session, user: User) -> dict:
    with tenancy.unscoped(db):
        owned = _owned(db, user)
        member_of = db.query(Membership).filter_by(user_id=user.id).all()
        sessions = db.query(AuthSession).filter_by(user_id=user.id).all()
        my_actions = db.query(AuditLog).filter(AuditLog.actor.in_([f"user:{user.id}", f"admin:{user.id}"])) \
            .order_by(AuditLog.id).all()
        workspaces = []
        for w in owned:
            content = {}
            for model in _tenant_models():
                if model in _SKIP_MODELS:
                    continue
                rows = db.query(model).filter(model.workspace_id == w.id).order_by(model.id).all()
                if rows:
                    content[model.__tablename__] = [_row(r) for r in rows]
            workspaces.append({
                "workspace": _row(w),
                "members": [_row(m) for m in db.query(Membership).filter_by(workspace_id=w.id)],
                "subscription": [_row(s) for s in db.query(Subscription).filter_by(workspace_id=w.id)],
                "payments": [_row(p) for p in db.query(Payment).filter_by(workspace_id=w.id).order_by(Payment.id)],
                "credit_ledger": [_row(c) for c in db.query(CreditEntry).filter_by(workspace_id=w.id)
                                  .order_by(CreditEntry.id)],
                "content": content,
            })
    audit(db, "account.export", "user", user.id, {"workspaces": [w.id for w in owned]})
    db.commit()
    return {
        "export_version": EXPORT_VERSION,
        "exported_at": utcnow().isoformat() + "Z",
        "service": "Mindalgi",
        "note": ("Your account and the workspaces you own. Media files (videos, images, audio) are referenced by "
                 "path; download them from the Library. Secrets such as your password and TikTok access tokens "
                 "are never included."),
        "account": _row(user),
        "memberships": [_row(m) for m in member_of],
        "sign_in_sessions": [_row(s) for s in sessions],
        "your_activity": [_row(a) for a in my_actions],
        "owned_workspaces": workspaces,
    }


# ---------------------------------------------------------------- delete
def deletion_blockers(db: Session, user: User) -> list[str]:
    """Reasons the account can't be deleted yet, in words the person can act on. Empty = can delete."""
    problems = []
    if user.is_admin and db.query(User).filter(User.role == "ADMIN", User.is_active.is_(True),
                                               User.id != user.id).count() == 0:
        problems.append("You're the only admin. Make someone else an admin first, so Mindalgi still has one.")
    for w in _owned(db, user):
        if not w.is_active:
            continue
        sub = billing.get_sub(db, w.id)
        if sub.stripe_subscription_id and sub.status in ("active", "trialing", "past_due"):
            problems.append(f"“{w.name}” has a live {sub.plan_code} subscription. Cancel it in Billing first, "
                            "so you aren't charged again.")
        others = db.query(Membership).filter(Membership.workspace_id == w.id, Membership.user_id != user.id).count()
        if others:
            problems.append(f"“{w.name}” has {others} other member{'s' if others != 1 else ''}. Remove them in "
                            "Team first: deleting your account deletes this workspace's content.")
    return problems


def _media_files(db: Session, ws_id: int) -> set[Path]:
    """Files under the media folder that this workspace's rows point to."""
    root = get_settings().media_dir.resolve()
    found: set[Path] = set()
    for model in _tenant_models():
        cols = [c.key for c in model.__table__.columns if c.name.endswith("path")]
        if not cols:
            continue
        for row in db.query(model).filter(model.workspace_id == ws_id):
            for c in cols:
                v = getattr(row, c, None)
                if not v or not isinstance(v, str):
                    continue
                p = Path(v)
                p = (p if p.is_absolute() else root / p).resolve()
                if p.is_relative_to(root) and p != root:
                    found.add(p)
    return found


def _files_used_elsewhere(db: Session, ws_ids: set[int], files: set[Path]) -> set[Path]:
    """Files some other workspace also points to (shared cache entries): keep those."""
    if not files:
        return set()
    root = get_settings().media_dir.resolve()
    used: set[Path] = set()
    for model in _tenant_models():
        cols = [c.key for c in model.__table__.columns if c.name.endswith("path")]
        if not cols:
            continue
        for row in db.query(model).filter(model.workspace_id.notin_(ws_ids) | model.workspace_id.is_(None)):
            for c in cols:
                v = getattr(row, c, None)
                if isinstance(v, str) and v:
                    p = Path(v)
                    p = (p if p.is_absolute() else root / p).resolve()
                    if p in files:
                        used.add(p)
    return used


def _revoke_tiktok(db: Session, acc: TikTokAccount) -> int:
    """Ask TikTok to revoke the access token (best effort; the local copy is deleted either way)."""
    if acc.is_mock:
        return 0
    from ..security import decrypt, get_secret
    from .tiktok import API

    try:
        import httpx

        httpx.post(f"{API}/oauth/revoke/", timeout=20, data={
            "client_key": get_secret(db, "TIKTOK_CLIENT_KEY"), "client_secret": get_secret(db, "TIKTOK_CLIENT_SECRET"),
            "token": decrypt(acc.access_token_enc)})
        return 1
    except Exception as e:  # noqa: BLE001
        log.warning("TikTok token revoke failed during account deletion: %s", e)
        return 0


def delete(db: Session, user: User, password: str) -> dict:
    if not accounts.verify_password(password or "", user.password_hash):
        raise AccountError("That password is incorrect.", 401)
    problems = deletion_blockers(db, user)
    if problems:
        raise AccountError(" ".join(problems), 409)

    email, name, uid = user.email, user.name, user.id
    with tenancy.unscoped(db):
        owned = [w for w in _owned(db, user)]
        ws_ids = {w.id for w in owned}
        files: set[Path] = set()
        for w in owned:
            files |= _media_files(db, w.id)
        files -= _files_used_elsewhere(db, ws_ids, files)

        revoked = 0
        for w in owned:
            for acc in db.query(TikTokAccount).filter(TikTokAccount.workspace_id == w.id).all():
                revoked += _revoke_tiktok(db, acc)
        removed_rows = 0
        for model in _tenant_models():
            if model in _KEEP_ON_DELETE or not ws_ids:
                continue
            removed_rows += db.query(model).filter(model.workspace_id.in_(ws_ids)) \
                .delete(synchronize_session=False)
        for w in owned:
            w.is_active = False
            w.name = f"Deleted workspace {w.id}"

        db.query(Membership).filter_by(user_id=uid).delete()
        db.query(AuthSession).filter_by(user_id=uid).delete()
        db.query(AuthToken).filter_by(user_id=uid).delete()
        db.query(Invite).filter(Invite.email == email, Invite.accepted_at.is_(None)).update({"revoked": True})
        if ws_ids:
            db.query(Invite).filter(Invite.workspace_id.in_(ws_ids), Invite.accepted_at.is_(None)).update(
                {"revoked": True}, synchronize_session=False)
        user.email = f"deleted-{uid}@deleted.invalid"
        user.name = ""
        user.password_hash = accounts.hash_password(secrets.token_urlsafe(32))
        user.is_active = False
        user.set_role("USER")
        user.active_workspace_id = None
        user.email_verified_at = None
        user.deleted_at = utcnow()
        audit(db, "account.deleted", "user", uid, {"workspaces": sorted(ws_ids), "rows_deleted": removed_rows,
                                                   "files": len(files), "tiktok_revoked": revoked},
              actor=f"user:{uid}")
        db.commit()

    deleted_files = 0
    for f in files:
        try:
            if f.is_file():
                f.unlink()
                deleted_files += 1
        except OSError as e:
            log.warning("Couldn't delete a media file of deleted account %s: %s", uid, e)

    _notify_deleted(db, email, name)
    return {"ok": True, "workspaces_deleted": len(ws_ids), "files_deleted": deleted_files}


def _notify_deleted(db: Session, to: str, name: str) -> None:
    from . import email as mail

    try:
        mail.send(db, to, "Your Mindalgi account was deleted",
                  f"Hi{(' ' + name) if name else ''},\n\nYour Mindalgi account and the content of the workspaces you "
                  "owned have been deleted, and you've been signed out everywhere. Payment records are kept as the "
                  "law requires.\n\nIf you didn't do this, reply to this email straight away.\n",
                  purpose="account_deleted")
    except (mail.EmailNotConfigured, mail.EmailSendError) as e:
        log.warning("Account-deleted notice not sent: %s", e)
