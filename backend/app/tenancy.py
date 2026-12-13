"""Workspace isolation.

A request's Session carries the signed-in workspace in `session.info["workspace_id"]`. Every ORM SELECT,
UPDATE and DELETE touching a TenantMixin model is then filtered to that workspace, and new tenant rows are
stamped with it, so existing service code stays unchanged and cannot read another workspace's data.

A Session without a workspace (background scheduler, Stripe webhooks, admin pages, tests) is unscoped.
"""
from __future__ import annotations

from contextlib import contextmanager

from sqlalchemy import event
from sqlalchemy.orm import ORMExecuteState, Session, with_loader_criteria

from .models import TenantMixin

KEY = "workspace_id"


def scope(db: Session, workspace_id: int | None) -> Session:
    if workspace_id is None:
        db.info.pop(KEY, None)
    else:
        db.info[KEY] = int(workspace_id)
    return db


def current(db: Session) -> int | None:
    return db.info.get(KEY)


@contextmanager
def unscoped(db: Session):
    """Temporarily see every workspace (platform-wide budgets, admin reports)."""
    prev = db.info.pop(KEY, None)
    try:
        yield db
    finally:
        if prev is not None:
            db.info[KEY] = prev


@event.listens_for(Session, "do_orm_execute")
def _filter_to_workspace(state: ORMExecuteState) -> None:
    ws = state.session.info.get(KEY)
    if ws is None or state.is_column_load or state.execution_options.get("all_workspaces"):
        return
    if state.is_select or state.is_update or state.is_delete:
        state.statement = state.statement.options(
            with_loader_criteria(TenantMixin, lambda cls: cls.workspace_id == ws, include_aliases=True))


@event.listens_for(Session, "before_flush")
def _stamp_new_rows(session: Session, _ctx, _instances) -> None:
    ws = session.info.get(KEY)
    for obj in session.new:
        if isinstance(obj, TenantMixin):
            if obj.workspace_id is None and ws is not None:
                obj.workspace_id = ws
            elif ws is not None and obj.workspace_id != ws:
                raise PermissionError("Refusing to write a row into another workspace")
