"""Credit wallet: one per workspace, made of lots with their own expiry.

Rules (also shown to users on the billing page):
* Plan credits are granted at the start of each monthly credit cycle and expire at its end (no rollover).
  Annual plans receive their allowance monthly, not all at once.
* Purchased credit packs expire `validity_days` after purchase (default 12 months) and survive plan
  changes and cancellation.
* Charges always use the lot that expires first (plan credits before pack credits).
* A failed job is refunded to the lots it came from; if that lot has expired meanwhile, the refund is a
  new lot valid for 30 days.
* Paid provider calls are charged from their actual list cost after the call; the pre-call check makes
  sure the estimate is covered, so the wallet can dip below zero only by the difference between estimate
  and actual. A negative balance is repaid from the next grant.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import tenancy
from ..models import CreditEntry, CreditLot, utcnow
from .app_settings import get_setting


class InsufficientCredits(Exception):
    def __init__(self, needed: float, balance: float, what: str):
        super().__init__(f"{what} needs {needed:g} credits but your wallet has {balance:g}. "
                         "Buy a credit pack or upgrade your plan on the Billing page.")
        self.needed, self.balance, self.what = needed, balance, what


def _ws(db: Session, workspace_id: int | None) -> int | None:
    return workspace_id if workspace_id is not None else tenancy.current(db)


def _lots(db: Session, ws: int | None):
    q = db.query(CreditLot)
    return q.filter(CreditLot.workspace_id.is_(None)) if ws is None else q.filter(CreditLot.workspace_id == ws)


def _entry(db: Session, ws: int | None, **kw) -> CreditEntry:
    e = CreditEntry(workspace_id=ws, **kw)
    db.add(e)
    return e


def expire_lots(db: Session, ws: int | None) -> None:
    now = utcnow()
    for lot in _lots(db, ws).filter(CreditLot.expired.is_(False), CreditLot.expires_at.isnot(None),
                                    CreditLot.expires_at <= now).all():
        if lot.remaining > 0:
            _entry(db, ws, delta=-round(lot.remaining, 4), kind="expiry",
                   description=f"Expired: {lot.description}"[:300], ref_type="credit_lot", ref_id=lot.id)
        lot.remaining = 0.0 if lot.remaining > 0 else lot.remaining
        lot.expired = True
    db.flush()


def balance(db: Session, workspace_id: int | None = None, *, cycle: bool = True) -> float:
    ws = _ws(db, workspace_id)
    if cycle and ws is not None:
        from . import billing

        billing.ensure_credit_cycle(db, ws)
    expire_lots(db, ws)
    v = db.query(func.coalesce(func.sum(CreditLot.remaining), 0.0)).filter(
        CreditLot.expired.is_(False), (CreditLot.workspace_id.is_(None) if ws is None else CreditLot.workspace_id == ws)
    ).scalar()
    db.commit()
    return round(float(v or 0.0), 2)


def buckets(db: Session, ws: int) -> dict:
    balance(db, ws)
    out: dict[str, float] = {}
    for lot in _lots(db, ws).filter(CreditLot.expired.is_(False), CreditLot.remaining != 0).all():
        key = {"upgrade": "plan", "legacy": "carried over", "refund": "bonus", "admin": "bonus"}.get(lot.source, lot.source)
        out[key] = round(out.get(key, 0.0) + lot.remaining, 2)
    return out


def grant(db: Session, ws: int | None, amount: float, *, source: str, kind: str, description: str,
          expires_at: datetime | None, grant_key: str | None = None, ref_type: str | None = None,
          ref_id: str | None = None, user_id: int | None = None, commit: bool = True) -> CreditLot | None:
    """Add a lot. Idempotent per grant_key (webhook retries, repeated cycle checks).
    commit=False leaves the lot in the caller's transaction (e.g. account creation, which is all-or-nothing)."""
    if amount <= 0:
        return None
    if grant_key and db.query(CreditLot).filter_by(grant_key=grant_key).first():
        return None
    lot = CreditLot(workspace_id=ws, source=source, description=description[:300], amount=float(amount),
                    remaining=float(amount), expires_at=expires_at, grant_key=grant_key, ref_type=ref_type,
                    ref_id=str(ref_id) if ref_id is not None else None)
    try:
        with db.begin_nested():  # a concurrent request may have just granted the same key
            db.add(lot)
            db.flush()
    except IntegrityError:
        if grant_key and db.query(CreditLot).filter_by(grant_key=grant_key).first():
            return None
        raise
    _repay_overdraft(db, ws, lot)
    _entry(db, ws, delta=float(amount), kind=kind, description=description[:300], ref_type="credit_lot",
           ref_id=lot.id, period=utcnow().strftime("%Y-%m"), user_id=user_id)
    if commit:
        db.commit()
    return lot


def _repay_overdraft(db: Session, ws: int | None, lot: CreditLot) -> None:
    for debt in _lots(db, ws).filter(CreditLot.source == "overdraft", CreditLot.remaining < 0).all():
        pay = min(lot.remaining, -debt.remaining)
        if pay <= 0:
            break
        debt.remaining += pay
        lot.remaining -= pay


def charge(db: Session, amount: float, kind: str, description: str, ref_type: str | None, ref_id,
           *, workspace_id: int | None = None, provider_cost_usd: float | None = None,
           allow_overdraft: bool = False, user_id: int | None = None,
           enforce_limits: bool = True) -> CreditEntry | None:
    ws = _ws(db, workspace_id)
    amount = round(float(amount), 4)
    if amount <= 0:
        return None
    if enforce_limits and not allow_overdraft and ws is not None and kind in USAGE_KINDS:
        from . import permissions

        permissions.require_quota(db, ws, "daily_credits", amount)
    bal = balance(db, ws)
    if amount > bal + 1e-9 and not allow_overdraft:
        raise InsufficientCredits(amount, bal, description)
    left, allocations = amount, []
    lots = _lots(db, ws).filter(CreditLot.expired.is_(False), CreditLot.remaining > 0).order_by(
        CreditLot.expires_at.is_(None), CreditLot.expires_at, CreditLot.id).all()
    for lot in lots:
        take = min(lot.remaining, left)
        if take <= 0:
            continue
        lot.remaining = round(lot.remaining - take, 4)
        allocations.append([lot.id, round(take, 4)])
        left = round(left - take, 4)
        if left <= 0:
            break
    if left > 0:  # only reachable with allow_overdraft (actual cost above the checked estimate)
        debt = CreditLot(workspace_id=ws, source="overdraft", description="Usage above balance", amount=-left,
                         remaining=-left, expires_at=None)
        db.add(debt)
        db.flush()
        allocations.append([debt.id, left])
    e = _entry(db, ws, delta=-amount, kind=kind, description=description[:300], ref_type=ref_type,
               ref_id=ref_id if isinstance(ref_id, int) or ref_id is None else None,
               allocations=allocations, provider_cost_usd=provider_cost_usd, user_id=user_id)
    db.commit()
    return e


def refund(db: Session, amount: float, description: str, ref_type: str, ref_id: int,
           *, workspace_id: int | None = None) -> None:
    """Give credits back to the lots the matching charge(s) used."""
    ws = _ws(db, workspace_id)
    left = round(float(amount), 4)
    if left <= 0:
        return
    charges = db.query(CreditEntry).filter(
        CreditEntry.ref_type == ref_type, CreditEntry.ref_id == ref_id, CreditEntry.delta < 0,
        CreditEntry.allocations.isnot(None),
        (CreditEntry.workspace_id.is_(None) if ws is None else CreditEntry.workspace_id == ws)
    ).order_by(CreditEntry.id.desc()).all()
    restored = []
    now = utcnow()
    for ch in charges:
        for lot_id, amt in reversed(ch.allocations or []):
            if left <= 0:
                break
            lot = db.get(CreditLot, lot_id)
            give = min(amt, left)
            if lot is None or lot.source == "overdraft":
                continue
            if lot.expired or (lot.expires_at and lot.expires_at <= now):
                lot = CreditLot(workspace_id=ws, source="refund", description=f"Refund: {description}"[:300],
                                amount=give, remaining=0.0, expires_at=now + timedelta(days=30))
                db.add(lot)
                db.flush()
            lot.remaining = round(lot.remaining + give, 4)
            restored.append([lot.id, give])
            left = round(left - give, 4)
    if left > 0:  # no matching charge found (legacy entries): plain bonus lot
        lot = CreditLot(workspace_id=ws, source="refund", description=f"Refund: {description}"[:300], amount=left,
                        remaining=left, expires_at=now + timedelta(days=30))
        db.add(lot)
        db.flush()
        restored.append([lot.id, left])
    _entry(db, ws, delta=round(float(amount), 4), kind="refund", description=description[:300], ref_type=ref_type,
           ref_id=ref_id, allocations=restored)
    db.commit()


def clawback(db: Session, ws: int, lot: CreditLot, amount: float, description: str) -> float:
    """Remove up to `amount` unused credits from a lot (refunded or disputed pack purchase)."""
    take = round(min(max(lot.remaining, 0.0), amount), 4)
    if take > 0:
        lot.remaining = round(lot.remaining - take, 4)
        _entry(db, ws, delta=-take, kind="clawback", description=description[:300], ref_type="credit_lot",
               ref_id=lot.id)
    db.commit()
    return take


def expire_source(db: Session, ws: int, sources: tuple[str, ...], reason: str) -> None:
    """End lots early (an immediate cancellation ends the plan credits of the current cycle)."""
    now = utcnow()
    for lot in _lots(db, ws).filter(CreditLot.source.in_(sources), CreditLot.expired.is_(False)).all():
        if lot.expires_at is None or lot.expires_at > now:
            lot.expires_at = now
    db.flush()
    expire_lots(db, ws)
    db.commit()
    _ = reason


# ---------------------------------------------------------------- local processing prices
def analysis_cost(db: Session, duration_s: float) -> float:
    cfg = get_setting(db, "billing")
    return round(max(1, math.ceil((duration_s or 0) / 60)) * float(cfg["analysis_per_source_minute"]), 2)


def render_cost(db: Session, output_s: float) -> float:
    cfg = get_setting(db, "billing")
    return round(max(float(cfg["min_render_charge"]),
                     math.ceil(max(output_s, 1) / 60) * float(cfg["render_per_output_minute"])), 2)


USAGE_KINDS = ("analysis", "clip_render", "video_render", "ai_video", "image", "voice", "llm", "usage")


def usage_breakdown(db: Session, ws: int, since: datetime) -> dict:
    rows = db.query(CreditEntry.kind, func.sum(CreditEntry.delta), func.count(CreditEntry.id)).filter(
        CreditEntry.workspace_id == ws, CreditEntry.created_at >= since,
        CreditEntry.kind.in_(USAGE_KINDS + ("refund",))).group_by(CreditEntry.kind).all()
    out = {k: {"credits": round(-float(v or 0), 2), "count": n} for k, v, n in rows}
    refunded = out.pop("refund", {"credits": 0})["credits"]
    used = sum(v["credits"] for v in out.values()) + refunded  # refunds are positive deltas => negative here
    return {"by_kind": out, "used": round(max(0.0, used), 2), "refunded": round(-refunded, 2)}


def ledger(db: Session, ws: int, limit: int = 50, offset: int = 0) -> list[dict]:
    rows = db.query(CreditEntry).filter(CreditEntry.workspace_id == ws).order_by(CreditEntry.id.desc()) \
        .offset(offset).limit(limit).all()
    return [{"id": e.id, "at": e.created_at.isoformat(), "delta": round(e.delta, 2), "kind": e.kind,
             "description": e.description, "ref_type": e.ref_type, "ref_id": e.ref_id} for e in rows]


def lots(db: Session, ws: int) -> list[dict]:
    balance(db, ws)
    rows = _lots(db, ws).filter(CreditLot.expired.is_(False), CreditLot.remaining != 0).order_by(
        CreditLot.expires_at.is_(None), CreditLot.expires_at).all()
    return [{"id": l.id, "source": l.source, "description": l.description, "amount": l.amount,
             "remaining": round(l.remaining, 2), "expires_at": l.expires_at.isoformat() if l.expires_at else None}
            for l in rows]
