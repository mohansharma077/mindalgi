"""Request authentication: who is signed in, which workspace they're working in, and what they may do."""
from __future__ import annotations

from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from . import tenancy
from .db import get_db
from .models import User, Workspace
from .services import accounts, permissions

COOKIE = "vm_session"


@dataclass
class Ctx:
    user: User
    workspace: Workspace
    role: str

    @property
    def ws(self) -> int:
        return self.workspace.id


def _token(request: Request) -> str | None:
    return request.cookies.get(COOKIE)


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    found = accounts.session_user(db, _token(request))
    if not found:
        raise HTTPException(401, "Please sign in")
    user = found[1]
    if not user.email_verified:  # defence in depth: sign-in already refuses unverified accounts
        raise HTTPException(403, {"message": accounts.UNVERIFIED, "code": "email_unverified"})
    db.info["actor"] = f"{'admin' if user.is_admin else 'user'}:{user.id}"  # read by security.audit
    return user


def current_ctx(request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)) -> Ctx:
    """Signed-in user + active workspace. Scopes this request's DB session to that workspace."""
    ws_id = user.active_workspace_id
    role = accounts.role_in(db, user, ws_id) if ws_id else None
    if role is None:
        ms = accounts.memberships(db, user)
        if not ms:
            raise HTTPException(403, "You're not a member of any workspace")
        ws_id, role = ms[0]["id"], ms[0]["role"]
        user.active_workspace_id = ws_id
        db.commit()
    ws = db.get(Workspace, ws_id)
    if ws is None or not ws.is_active:
        raise HTTPException(403, "This workspace is suspended. Contact support.")
    tenancy.scope(db, ws.id)
    ctx = Ctx(user=user, workspace=ws, role=role)
    request.state.ctx = ctx
    return ctx


def studio_access(request: Request, ctx: Ctx = Depends(current_ctx), db: Session = Depends(get_db)) -> Ctx:
    """Every studio request: workspace role (read/write) and, for changes, the plan's feature for this route."""
    route = request.scope.get("route")
    template = getattr(route, "path", None) or request.url.path
    from .services.costs import PlanLimit

    try:
        permissions.authorize_request(db, request.method, template, ctx.ws, ctx.role)
    except PlanLimit as e:
        raise HTTPException(403, {"plan_limit": True, "message": str(e)}) from e
    return ctx


def billing_manager(ctx: Ctx = Depends(current_ctx)) -> Ctx:
    if not permissions.workspace_can(ctx.role, "billing.manage"):
        raise HTTPException(403, "Only the workspace owner or an admin can manage billing and the team")
    return ctx


def platform_admin(db: Session = Depends(get_db), user: User = Depends(current_user)) -> User:
    """Admin API: the ADMIN role, checked on the server for every request. Sees all workspaces (unscoped)."""
    permissions.require_role_permission(user, "platform.dashboard")
    tenancy.scope(db, None)
    return user


def platform_permission(permission: str):
    """Finer-grained admin check for one endpoint, e.g. Depends(platform_permission("platform.roles"))."""
    def dep(user: User = Depends(platform_admin)) -> User:
        permissions.require_role_permission(user, permission)
        return user
    return dep
