"""Sign-up, sign-in, workspaces and team management."""
from __future__ import annotations

import logging

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..deps import COOKIE, Ctx, billing_manager, current_ctx, current_user
from ..models import Invite, Membership, User, Workspace, utcnow
from ..security import audit
from ..services import account_data, accounts, billing, plans, ratelimit
from ..services import email as mail

router = APIRouter(prefix="/api")
log = logging.getLogger("mindalgi.auth")


def _set_cookie(resp: Response, token: str) -> None:
    resp.set_cookie(COOKIE, token, max_age=accounts.SESSION_DAYS * 86400, httponly=True, samesite="lax",
                    secure=get_settings().environment == "production", path="/")


def _guard(fn):
    try:
        return fn()
    except accounts.LoginError as e:
        raise HTTPException(e.status, {"message": str(e), "code": e.code}) from e
    except accounts.AuthError as e:
        raise HTTPException(e.status, str(e)) from e


class SignupBody(BaseModel):
    email: str
    password: str
    name: str = ""
    workspace_name: str | None = None
    invite_token: str | None = None


class LoginBody(BaseModel):
    email: str
    password: str


@router.post("/auth/signup", status_code=201)
def signup(body: SignupBody, request: Request, db: Session = Depends(get_db)):
    """Creates an UNVERIFIED account and emails a one-time link. No session until the address is confirmed."""
    ip = ratelimit.client_ip(request)
    ratelimit.hit("signup:ip", ip)
    try:
        user = accounts.signup(db, email=body.email, password=body.password, name=body.name,
                               workspace_name=body.workspace_name, invite_token=body.invite_token)
    except accounts.AuthError as e:
        log.info("Sign-up refused (%s): %s", e.status, e)
        raise HTTPException(e.status, str(e)) from e
    sent, problem = _send_verification(db, user, ip)
    return {"ok": True, "verification_sent": sent, "email": user.email, "problem": problem,
            "message": f"We've sent a confirmation link to {user.email}. Open it to activate your account."
            if sent else problem}


def _send_verification(db: Session, user: User, ip: str | None) -> tuple[bool, str | None]:
    try:
        accounts.send_verification(db, user, ip)
        return True, None
    except mail.EmailNotConfigured:
        log.error("Verification email for account %s not sent: email (SMTP) isn't configured", user.id)
        return False, ("Your account was created, but this server can't send email yet, so the confirmation "
                       "link couldn't be sent. The site's admin has to set up email first (or confirm your "
                       "address for you). Then use “Resend confirmation email”.")
    except mail.EmailSendError as e:
        return False, f"Your account was created, but the confirmation email couldn't be sent: {e}"


@router.post("/auth/login")
def login(body: LoginBody, request: Request, response: Response, db: Session = Depends(get_db)):
    ip = ratelimit.client_ip(request)
    ratelimit.hit("login:ip", ip)
    ratelimit.hit("login:email", (body.email or "").strip())
    user = _guard(lambda: accounts.login(db, body.email, body.password))
    _set_cookie(response, accounts.create_session(db, user, ip, request.headers.get("user-agent")))
    return {"ok": True, "role": user.role, "redirect": "/admin" if user.is_admin else "/"}


class TokenBody(BaseModel):
    token: str


class EmailBody(BaseModel):
    email: str


class ResetBody(BaseModel):
    token: str
    password: str


@router.post("/auth/verify-email")
def verify_email(body: TokenBody, request: Request, db: Session = Depends(get_db)):
    ratelimit.hit("verify:ip", ratelimit.client_ip(request))
    user = _guard(lambda: accounts.verify_email(db, body.token))
    return {"ok": True, "email": user.email, "message": "Your email is confirmed. You can sign in now."}


GENERIC_RESEND = ("If that address has an account waiting for confirmation, we've sent a new link. "
                  "Check your inbox and spam folder.")


@router.post("/auth/resend-verification")
def resend_verification(body: EmailBody, request: Request, db: Session = Depends(get_db)):
    """Same reply whether or not the address is registered or already confirmed (no account discovery)."""
    ip = ratelimit.client_ip(request)
    ratelimit.hit("resend:ip", ip)
    ratelimit.hit("resend:email", (body.email or "").strip())
    try:
        email = accounts.normalise_email(body.email)
    except accounts.AuthError as e:
        raise HTTPException(400, str(e)) from e
    user = db.query(User).filter(User.email == email, User.deleted_at.is_(None)).one_or_none()
    if user is not None and user.is_active and not user.email_verified:
        sent, problem = _send_verification(db, user, ip)
        if not sent and not mail.is_configured(db):
            # Saying "email isn't set up" reveals nothing about this address: it's true for every request.
            raise HTTPException(503, {"message": "This server can't send email yet. Ask the site's admin to set "
                                                 "up email or confirm your address.", "code": "email_unavailable"})
    return {"ok": True, "message": GENERIC_RESEND}


GENERIC_FORGOT = ("If an account exists for that email, we've sent a link to reset your password. "
                  "It expires in {m} minutes. Check your spam folder if it doesn't arrive.")


@router.post("/auth/forgot-password")
def forgot_password(body: EmailBody, request: Request, tasks: BackgroundTasks, db: Session = Depends(get_db)):
    """Always the same answer, sent before any email work happens (constant timing): no account discovery."""
    ip = ratelimit.client_ip(request)
    ratelimit.hit("forgot:ip", ip)
    ratelimit.hit("forgot:email", (body.email or "").strip())
    tasks.add_task(_forgot_in_background, body.email, ip)
    return {"ok": True, "message": GENERIC_FORGOT.format(m=get_settings().reset_token_minutes)}


def _forgot_in_background(email: str, ip: str) -> None:
    from ..db import SessionLocal

    db = SessionLocal()
    try:
        accounts.request_password_reset(db, email, ip)
    except Exception:  # noqa: BLE001 - the reply has already gone out
        log.exception("Password reset request failed")
    finally:
        db.close()


@router.post("/auth/reset-password/check")
def check_reset(body: TokenBody, request: Request, db: Session = Depends(get_db)):
    """Lets the reset page say up front if a link is expired/used. POST, so the token never sits in a URL
    (and so never in access logs)."""
    ratelimit.hit("reset:ip", ratelimit.client_ip(request))
    _guard(lambda: accounts.check_token(db, body.token, "reset_password"))
    return {"ok": True}


@router.post("/auth/reset-password")
def reset_password(body: ResetBody, request: Request, response: Response, db: Session = Depends(get_db)):
    ratelimit.hit("reset:ip", ratelimit.client_ip(request))
    _guard(lambda: accounts.reset_password(db, body.token, body.password))
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True, "message": "Your password has been changed. Sign in with your new password."}


@router.post("/auth/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    accounts.end_session(db, request.cookies.get(COOKIE))
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@router.get("/auth/me")
def me(ctx: Ctx = Depends(current_ctx), db: Session = Depends(get_db)):
    st = billing.status_view(db, ctx.ws)
    return {"user": {"id": ctx.user.id, "email": ctx.user.email, "name": ctx.user.name, "is_admin": ctx.user.is_admin,
                     "role": ctx.user.role, "email_verified": ctx.user.email_verified,
                     "email_verified_at": ctx.user.email_verified_at.isoformat() if ctx.user.email_verified_at else None},
            "workspace": {"id": ctx.ws, "name": ctx.workspace.name, "role": ctx.role},
            "workspaces": accounts.memberships(db, ctx.user),
            "billing": {"plan": st["plan"]["code"], "plan_name": st["plan"]["name"], "status": st["status"],
                        "balance": st["balance"], "cancel_at_period_end": st["cancel_at_period_end"],
                        "current_period_end": st["current_period_end"], "grace_until": st["grace_until"],
                        "payment_failed": bool(st["payment_failed_at"])}}


@router.get("/auth/status")
def auth_status(request: Request, db: Session = Depends(get_db)):
    """Public: is anyone signed in, and can new people sign up?"""
    from ..services.app_settings import get_setting

    found = accounts.session_user(db, request.cookies.get(COOKIE))
    return {"signed_in": bool(found), "needs_admin": db.query(User).filter(User.role == "ADMIN").count() == 0,
            "public_signup": bool(get_setting(db, "billing").get("public_signup", True))}


class PasswordBody(BaseModel):
    current: str
    new: str


@router.post("/auth/password")
def change_password(body: PasswordBody, response: Response, user: User = Depends(current_user),
                    db: Session = Depends(get_db)):
    _guard(lambda: accounts.change_password(db, user, body.current, body.new))
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True, "signed_out": True}


class SwitchBody(BaseModel):
    workspace_id: int


@router.post("/auth/workspace")
def switch_workspace(body: SwitchBody, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not accounts.role_in(db, user, body.workspace_id):
        raise HTTPException(403, "You're not a member of that workspace")
    user.active_workspace_id = body.workspace_id
    db.commit()
    return {"ok": True}


class NewWorkspace(BaseModel):
    name: str


@router.post("/workspaces")
def new_workspace(body: NewWorkspace, user: User = Depends(current_user), db: Session = Depends(get_db)):
    ws = accounts.create_workspace(db, user, body.name)
    return {"id": ws.id, "name": ws.name,
            "note": "Extra workspaces have their own plan and wallet. Free monthly credits go to your first workspace only."}


class RenameWorkspace(BaseModel):
    name: str


@router.patch("/workspace")
def rename_workspace(body: RenameWorkspace, ctx: Ctx = Depends(billing_manager), db: Session = Depends(get_db)):
    ctx.workspace.name = body.name.strip()[:120] or ctx.workspace.name
    db.commit()
    return {"ok": True}


# ---------------------------------------------------------------- team
@router.get("/team")
def team(ctx: Ctx = Depends(current_ctx), db: Session = Depends(get_db)):
    plan = billing.effective_plan(db, ctx.ws)
    rows = db.query(Membership, User).join(User, User.id == Membership.user_id) \
        .filter(Membership.workspace_id == ctx.ws).order_by(Membership.id).all()
    invites = db.query(Invite).filter(Invite.workspace_id == ctx.ws, Invite.accepted_at.is_(None),
                                      Invite.revoked.is_(False), Invite.expires_at > utcnow()).all()
    return {"seats": plan.seats, "seats_used": accounts.seats_in_use(db, ctx.ws), "plan": plans.plan_dict(plan),
            "my_role": ctx.role,
            "members": [{"user_id": u.id, "email": u.email, "name": u.name, "role": m.role, "since": m.created_at.isoformat(),
                         "you": u.id == ctx.user.id} for m, u in rows],
            "invites": [{"id": i.id, "email": i.email, "role": i.role, "expires_at": i.expires_at.isoformat()} for i in invites]}


class InviteBody(BaseModel):
    email: str
    role: str = "editor"


@router.post("/team/invites")
def invite(body: InviteBody, ctx: Ctx = Depends(billing_manager), db: Session = Depends(get_db)):
    token = _guard(lambda: accounts.create_invite(db, ctx.ws, ctx.user, body.email, body.role))
    link = f"{get_settings().frontend_origin.rstrip('/')}/invite/{token}"
    return {"link": link, "note": "No email service is connected: send this link to them yourself. It expires in 7 days."}


@router.delete("/team/invites/{invite_id}")
def revoke_invite(invite_id: int, ctx: Ctx = Depends(billing_manager), db: Session = Depends(get_db)):
    inv = db.query(Invite).filter_by(id=invite_id, workspace_id=ctx.ws).one_or_none()
    if inv:
        inv.revoked = True
        db.commit()
    return {"ok": True}


class RoleBody(BaseModel):
    role: str


@router.patch("/team/members/{user_id}")
def set_role(user_id: int, body: RoleBody, ctx: Ctx = Depends(billing_manager), db: Session = Depends(get_db)):
    if body.role not in ("admin", "editor", "viewer"):
        raise HTTPException(400, "Role must be admin, editor or viewer")
    m = db.query(Membership).filter_by(workspace_id=ctx.ws, user_id=user_id).one_or_none()
    if m is None or m.role == "owner":
        raise HTTPException(400, "The owner's role can't be changed")
    m.role = body.role
    audit(db, "team.role", "workspace", ctx.ws, {"user_id": user_id, "role": body.role})
    db.commit()
    return {"ok": True}


@router.delete("/team/members/{user_id}")
def remove_member(user_id: int, ctx: Ctx = Depends(current_ctx), db: Session = Depends(get_db)):
    if user_id != ctx.user.id and ctx.role not in ("owner", "admin"):
        raise HTTPException(403, "Only the owner or an admin can remove people")
    m = db.query(Membership).filter_by(workspace_id=ctx.ws, user_id=user_id).one_or_none()
    if m is None:
        raise HTTPException(404, "Not a member")
    if m.role == "owner":
        raise HTTPException(400, "The owner can't be removed")
    db.delete(m)
    audit(db, "team.remove", "workspace", ctx.ws, {"user_id": user_id})
    db.commit()
    return {"ok": True}


@router.get("/invites/{token}")
def invite_details(token: str, db: Session = Depends(get_db)):
    return _guard(lambda: accounts.invite_info(db, token))


@router.post("/invites/{token}/accept")
def accept(token: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    ws_id = _guard(lambda: accounts.accept_invite(db, token, user))
    ws = db.get(Workspace, ws_id)
    return {"ok": True, "workspace": ws.name if ws else ""}


@router.get("/permissions")
def my_permissions(ctx: Ctx = Depends(current_ctx), db: Session = Depends(get_db)):
    """Role, plan features, limits and current usage for the signed-in user's workspace (for the UI; the
    backend enforces the same rules on every request)."""
    from ..services import permissions

    return permissions.summary(db, ctx.user, ctx.ws, ctx.role)


# ---------------------------------------------------------------- your data: export and delete
class DeleteAccountBody(BaseModel):
    password: str
    confirm: str


@router.get("/account/export")
def export_account(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A copy of everything Mindalgi holds about you and the workspaces you own, as a JSON download."""
    import json

    data = account_data.export(db, user)
    name = f"mindalgi-export-{utcnow():%Y-%m-%d}.json"
    return Response(json.dumps(data, indent=2, ensure_ascii=False, default=str), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})


@router.get("/account/deletion")
def deletion_status(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Whether the account can be deleted now, and what deleting it removes."""
    owned = [w for w in db.query(Workspace).filter_by(owner_id=user.id, is_active=True)]
    return {"blockers": account_data.deletion_blockers(db, user),
            "owned_workspaces": [{"id": w.id, "name": w.name} for w in owned]}


@router.post("/account/delete")
def delete_account(body: DeleteAccountBody, response: Response, user: User = Depends(current_user),
                   db: Session = Depends(get_db)):
    ratelimit.hit("delete:user", str(user.id))
    if body.confirm.strip().upper() != "DELETE":
        raise HTTPException(400, "Type DELETE to confirm.")
    try:
        result = account_data.delete(db, user, body.password)
    except account_data.AccountError as e:
        raise HTTPException(e.status, str(e))
    response.delete_cookie(COOKIE, path="/")
    return result
