"""Subscriptions: checkout, plan changes, cancellation, renewals and payment failures.

Stripe is the source of truth. Local state only changes from data the backend fetched from Stripe itself:
signature-verified webhook events, or objects returned by our own server-to-server API calls. The browser's
return from Checkout is never trusted on its own.

Lifecycle rules
* Upgrade (more credits, or monthly -> annual): immediate, prorated invoice charged now. The change applies only
  if that payment succeeds (`payment_behavior=pending_if_incomplete`). The extra credits for the rest of the
  current credit cycle are granted pro rata.
* Downgrade (fewer credits, or annual -> monthly): scheduled for the end of the paid period with a Stripe
  subscription schedule; you keep the current plan and its credits until then.
* Cancel: at period end. Access and plan credits last until then, then the workspace returns to Free.
  Purchased packs are kept. Resume is possible until the period ends.
* Renewal: each paid invoice starts a new credit cycle (monthly plans); annual plans get a credit cycle every
  month of the paid year.
* Payment failure: the subscription becomes past_due; plan features continue for `grace_days` while Stripe
  retries the card, but no new credits are granted until an invoice is paid. If Stripe finally cancels or marks
  the subscription unpaid, the workspace returns to Free.
"""
from __future__ import annotations

import calendar
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import (CreditLot, CreditPack, Membership, Notification, Payment, Plan, StripeEvent, Subscription,
                      User, Workspace, utcnow)
from ..security import audit
from . import credits, plans
from . import stripe_gateway as sg

log = logging.getLogger("mindalgi.billing")
from .app_settings import get_setting

LIVE = ("active", "trialing", "past_due")


class BillingError(Exception):
    pass


# ---------------------------------------------------------------- time helpers
def ts(v) -> datetime | None:
    return datetime.fromtimestamp(int(v), tz=timezone.utc).replace(tzinfo=None) if v else None


def add_month(dt: datetime, n: int = 1) -> datetime:
    m = dt.month - 1 + n
    y, m = dt.year + m // 12, m % 12 + 1
    return dt.replace(year=y, month=m, day=min(dt.day, calendar.monthrange(y, m)[1]))


# ---------------------------------------------------------------- state
def get_sub(db: Session, ws: int) -> Subscription:
    sub = db.query(Subscription).filter_by(workspace_id=ws).one_or_none()
    if sub is None:
        sub = Subscription(workspace_id=ws, plan_code="free", status="free")
        db.add(sub)
        db.commit()
    return sub


def is_paid_active(sub: Subscription) -> bool:
    if sub.status in ("active", "trialing"):
        return True
    return sub.status == "past_due" and bool(sub.grace_until and sub.grace_until > utcnow())


def effective_plan(db: Session, ws: int) -> Plan:
    sub = get_sub(db, ws)
    return plans.get_plan(db, sub.plan_code if is_paid_active(sub) else "free")


def plan_for(db: Session, ws: int | None) -> Plan:
    return plans.get_plan(db, "free") if ws is None else effective_plan(db, ws)


def ensure_credit_cycle(db: Session, ws: int) -> None:
    """Grant Free-plan credits monthly, and annual-plan credits each month of the paid year."""
    sub = get_sub(db, ws)
    now = utcnow()
    if is_paid_active(sub):
        if sub.interval != "year" or sub.status == "past_due" or not sub.current_period_end:
            return  # monthly plans: credits come from each paid invoice
        while sub.credit_cycle_end and sub.credit_cycle_end <= now < sub.current_period_end:
            start = sub.credit_cycle_end
            end = min(add_month(start), sub.current_period_end)
            if not _claim_cycle(db, sub, start, end):
                return  # another request is granting this month's credits
            _grant_plan_cycle(db, ws, sub, plans.get_plan(db, sub.plan_code), start, end)
        return
    if sub.status == "past_due":
        return  # in dunning after grace: no grants until paid or canceled
    if sub.credit_cycle_end and now < sub.credit_cycle_end:
        return
    start = sub.credit_cycle_end or now
    if now - start > timedelta(days=31):
        start = now  # don't back-fill months nobody used
    end = add_month(start)
    free = plans.get_plan(db, "free")
    from .accounts import is_first_owned

    amount = free.monthly_credits if is_first_owned(db, ws) else 0
    prev = sub.credit_cycle_end
    if not _claim_cycle(db, sub, start, end):
        return  # another request is granting this cycle's credits
    credits.grant(db, ws, amount, source="plan", kind="plan_grant",
                  description=f"{free.name} plan monthly credits", expires_at=end,
                  grant_key=f"free:{ws}:after:{prev:%Y%m%d%H%M%S}" if prev else f"free:{ws}:first")
    db.commit()


def _claim_cycle(db: Session, sub: Subscription, start: datetime, end: datetime) -> bool:
    """Compare-and-set the credit cycle so that concurrent requests grant each cycle exactly once.
    Only the request whose UPDATE still sees the old cycle end wins; the others back off."""
    old = sub.credit_cycle_end
    cond = Subscription.credit_cycle_end.is_(None) if old is None else Subscription.credit_cycle_end == old
    n = db.query(Subscription).filter(Subscription.id == sub.id, cond).update(
        {"credit_cycle_start": start, "credit_cycle_end": end}, synchronize_session=False)
    if n != 1:
        db.expire(sub)  # nothing was written; just re-read the winner's cycle next time
        return False
    db.commit()
    db.refresh(sub)
    return True


def _grant_plan_cycle(db: Session, ws: int, sub: Subscription, plan: Plan, start: datetime, end: datetime) -> None:
    # A new cycle replaces the previous cycle's plan credits (no rollover; Free credits end when a plan starts).
    for lot in db.query(CreditLot).filter(CreditLot.workspace_id == ws, CreditLot.source.in_(["plan", "upgrade"]),
                                          CreditLot.expired.is_(False)).all():
        if lot.grant_key != f"cycle:{sub.stripe_subscription_id}:{start:%Y%m%d%H%M%S}" and \
                (lot.expires_at is None or lot.expires_at > start):
            lot.expires_at = min(start, utcnow())
    credits.expire_lots(db, ws)
    credits.grant(db, ws, plan.monthly_credits, source="plan", kind="plan_grant",
                  description=f"{plan.name} plan credits {start:%d %b}–{end:%d %b %Y}", expires_at=end,
                  grant_key=f"cycle:{sub.stripe_subscription_id}:{start:%Y%m%d%H%M%S}")
    sub.credit_cycle_start, sub.credit_cycle_end = start, end
    db.commit()


# ---------------------------------------------------------------- Stripe object parsing
def _item(sub_obj: dict) -> dict:
    items = (sub_obj.get("items") or {}).get("data") or []
    if not items:
        raise BillingError("Subscription has no items")
    return items[0]


def plan_from_price(db: Session, price) -> tuple[Plan | None, str]:
    if isinstance(price, str):
        price = {"id": price}
    pid = price.get("id")
    code = (price.get("metadata") or {}).get("plan_code")
    interval = ((price.get("recurring") or {}).get("interval")) or None
    plan = db.query(Plan).filter_by(code=code).one_or_none() if code else None
    if plan is None and pid:
        plan = db.query(Plan).filter((Plan.stripe_price_month_id == pid) | (Plan.stripe_price_year_id == pid)).first()
        if plan and not interval:
            interval = "year" if plan.stripe_price_year_id == pid else "month"
    return plan, interval or "month"


def _ws_for(db: Session, obj: dict) -> int | None:
    meta = obj.get("metadata") or {}
    if meta.get("workspace_id"):
        return int(meta["workspace_id"])
    if obj.get("client_reference_id"):
        return int(obj["client_reference_id"])
    sid = obj.get("subscription") or (obj.get("id") if obj.get("object") == "subscription" else None)
    if sid:
        row = db.query(Subscription).filter_by(stripe_subscription_id=sid).first()
        if row:
            return row.workspace_id
    cust = obj.get("customer")
    if cust:
        row = db.query(Subscription).filter_by(stripe_customer_id=cust).first()
        if row:
            return row.workspace_id
    return None


def _invoice_subscription_id(inv: dict) -> str | None:
    parent = inv.get("parent") or {}
    sd = parent.get("subscription_details") or {}
    return sd.get("subscription") or inv.get("subscription")


def notify(db: Session, ws: int, title: str, body: str = "", level: str = "info", link: str = "/billing") -> None:
    db.add(Notification(workspace_id=ws, title=title, body=body, level=level, link=link))


# ---------------------------------------------------------------- applying Stripe state
def sync_subscription(db: Session, sub_obj: dict, *, deleted: bool = False) -> Subscription | None:
    ws = _ws_for(db, sub_obj)
    if ws is None:
        return None
    row = get_sub(db, ws)
    if row.stripe_subscription_id and row.stripe_subscription_id != sub_obj["id"] and row.status in LIVE \
            and sub_obj.get("status") not in LIVE:
        return row  # a stale/abandoned subscription must not overwrite the live one
    old_plan = plans.get_plan(db, row.plan_code) if is_paid_active(row) else None
    item = _item(sub_obj)
    plan, interval = plan_from_price(db, item.get("price") or {})
    if plan is None:
        raise BillingError(f"Unknown price {item.get('price')!r}: sync plans to Stripe first")
    status = "canceled" if deleted else sub_obj.get("status", "incomplete")
    row.stripe_subscription_id = sub_obj["id"]
    row.stripe_customer_id = sub_obj.get("customer") or row.stripe_customer_id
    row.stripe_price_id = (item.get("price") or {}).get("id")
    row.plan_code, row.interval, row.status = plan.code, interval, status
    row.current_period_start = ts(item.get("current_period_start")) or row.current_period_start
    row.current_period_end = ts(item.get("current_period_end")) or row.current_period_end
    row.cancel_at_period_end = bool(sub_obj.get("cancel_at_period_end"))
    row.canceled_at = ts(sub_obj.get("canceled_at"))
    sched = sub_obj.get("schedule")
    row.stripe_schedule_id = sched if isinstance(sched, str) else (sched or {}).get("id")
    if not row.stripe_schedule_id:
        row.pending_plan_code = row.pending_interval = None
    elif not row.pending_plan_code:
        _read_schedule(db, row)
    if row.pending_plan_code == plan.code and row.pending_interval == interval:
        row.pending_plan_code = row.pending_interval = None
    if status in ("active", "trialing"):
        row.payment_failed_at = row.grace_until = None
    db.commit()

    if status in ("canceled", "unpaid", "incomplete_expired"):
        _end_paid_plan(db, ws, row, reason=status)
        return row
    if old_plan and status in ("active", "trialing") and plan.monthly_credits > old_plan.monthly_credits:
        _grant_upgrade(db, ws, row, old_plan, plan)
    elif old_plan and plan.code != old_plan.code:
        audit(db, "billing.plan_changed", "workspace", ws, {"from": old_plan.code, "to": plan.code}, actor="stripe")
        db.commit()
    return row


def _read_schedule(db: Session, row: Subscription) -> None:
    """A downgrade scheduled in the Customer Portal: read the next phase to show it."""
    try:
        sched = sg.get(db).retrieve_schedule(row.stripe_schedule_id)
    except Exception:  # noqa: BLE001 - informational only
        return
    now = int(utcnow().replace(tzinfo=timezone.utc).timestamp())
    for ph in sched.get("phases") or []:
        if (ph.get("start_date") or 0) > now:
            items = ph.get("items") or []
            if items:
                plan, interval = plan_from_price(db, items[0].get("price"))
                if plan:
                    row.pending_plan_code, row.pending_interval = plan.code, interval
            break


def _grant_upgrade(db: Session, ws: int, row: Subscription, old: Plan, new: Plan) -> None:
    """Pro-rata top-up for the rest of the current credit cycle (no new cycle starts)."""
    now = utcnow()
    start, end = row.credit_cycle_start, row.credit_cycle_end
    if not (start and end and end > now):
        return
    frac = max(0.0, min(1.0, (end - now).total_seconds() / max(1.0, (end - start).total_seconds())))
    extra = round((new.monthly_credits - old.monthly_credits) * frac)
    credits.grant(db, ws, extra, source="upgrade", kind="upgrade_grant",
                  description=f"Upgrade {old.name} → {new.name}: extra credits for the rest of this cycle",
                  expires_at=end, grant_key=f"upgrade:{row.stripe_subscription_id}:{new.code}:{start:%Y%m%d%H%M%S}")
    notify(db, ws, f"Upgraded to {new.name}", f"{extra:,} extra credits added for the rest of this cycle.", "info")
    db.commit()


def _end_paid_plan(db: Session, ws: int, row: Subscription, reason: str) -> None:
    """Back to Free: plan credits end now, purchased packs stay, a Free credit cycle starts."""
    credits.expire_source(db, ws, ("plan", "upgrade", "legacy"), reason)
    row.pending_plan_code = row.pending_interval = None
    row.credit_cycle_end = utcnow()
    notify(db, ws, "Your subscription has ended", "You're on the Free plan now. Purchased credit packs are kept.",
           "warning")
    audit(db, "billing.subscription_ended", "workspace", ws, {"reason": reason}, actor="stripe")
    db.commit()


def on_invoice_paid(db: Session, inv: dict) -> None:
    sid = _invoice_subscription_id(inv)
    if not sid:
        return
    sub_obj = sg.get(db).retrieve_subscription(sid)
    row = sync_subscription(db, sub_obj) or None
    ws = row.workspace_id if row else _ws_for(db, inv)
    if ws is None:
        return
    row = row or get_sub(db, ws)
    plan = plans.get_plan(db, row.plan_code)
    _record_payment(db, ws, inv, "paid", plan_code=plan.code)
    reason = inv.get("billing_reason")
    if reason in ("subscription_create", "subscription_cycle"):
        # Start of a paid period: first credit cycle of it (monthly plans: the whole period).
        start = row.current_period_start or utcnow()
        end = min(add_month(start), row.current_period_end) if row.interval == "year" else row.current_period_end
        _grant_plan_cycle(db, ws, row, plan, start, end or add_month(start))
        if reason == "subscription_create":
            notify(db, ws, f"Welcome to {plan.name}", f"{plan.monthly_credits:,} credits are in your wallet.")
        else:
            notify(db, ws, f"{plan.name} renewed", f"{plan.monthly_credits:,} fresh credits for this cycle.")
    elif reason == "subscription_update" and row.interval == "year" and row.credit_cycle_end is None:
        _grant_plan_cycle(db, ws, row, plan, row.current_period_start, add_month(row.current_period_start))
    if row.status == "past_due" and sub_obj.get("status") == "active":
        row.status = "active"
    row.payment_failed_at = row.grace_until = None
    db.commit()


def on_invoice_failed(db: Session, inv: dict) -> None:
    sid = _invoice_subscription_id(inv)
    ws = _ws_for(db, {"subscription": sid, "customer": inv.get("customer"), **({"metadata": {}})})
    if ws is None:
        return
    row = get_sub(db, ws)
    _record_payment(db, ws, inv, "failed", plan_code=row.plan_code)
    now = utcnow()
    if not row.payment_failed_at:
        row.payment_failed_at = now
        row.grace_until = now + timedelta(days=int(get_setting(db, "billing")["grace_days"]))
    if row.status in ("active", "trialing"):
        row.status = "past_due"
    nxt = ts(inv.get("next_payment_attempt"))
    notify(db, ws, "Payment failed — please update your card",
           f"We couldn't take your {plans.get_plan(db, row.plan_code).name} payment. Your plan stays active until "
           f"{row.grace_until:%d %b %Y}" + (f"; Stripe retries on {nxt:%d %b}." if nxt else "."), "error")
    audit(db, "billing.payment_failed", "workspace", ws, {"invoice": inv.get("id")}, actor="stripe")
    db.commit()


def _record_payment(db: Session, ws: int, inv: dict, status: str, plan_code: str | None) -> None:
    p = db.query(Payment).filter_by(stripe_id=inv["id"]).one_or_none()
    if p is None:
        p = Payment(workspace_id=ws, kind="subscription", stripe_id=inv["id"])
        db.add(p)
    p.amount_pence = int(inv.get("amount_paid") if status == "paid" else inv.get("amount_due") or 0)
    p.currency = inv.get("currency") or "gbp"
    p.status = status
    p.plan_code = plan_code
    p.billing_reason = inv.get("billing_reason")
    p.invoice_url = inv.get("hosted_invoice_url")
    if "livemode" in inv:
        p.livemode = bool(inv["livemode"])
    pays = ((inv.get("payments") or {}).get("data") or [])
    pi = ((pays[0].get("payment") or {}).get("payment_intent")) if pays else inv.get("payment_intent")
    p.payment_intent = pi if isinstance(pi, str) else p.payment_intent
    plan = plans.get_plan(db, plan_code)
    p.description = {"subscription_create": f"{plan.name} subscription", "subscription_cycle": f"{plan.name} renewal",
                     "subscription_update": f"Change to {plan.name} (prorated)"}.get(p.billing_reason or "",
                                                                                     f"{plan.name} invoice")


def on_checkout_completed(db: Session, cs: dict) -> None:
    ws = _ws_for(db, cs)
    if ws is None:
        return
    row = get_sub(db, ws)
    if cs.get("customer") and not row.stripe_customer_id:
        row.stripe_customer_id = cs["customer"]
        db.commit()
    meta = cs.get("metadata") or {}
    if cs.get("mode") == "subscription" and cs.get("subscription"):
        sync_subscription(db, sg.get(db).retrieve_subscription(cs["subscription"]))
    elif cs.get("mode") == "payment" and meta.get("kind") == "pack" and cs.get("payment_status") == "paid":
        _grant_pack(db, ws, cs)


def _grant_pack(db: Session, ws: int, cs: dict) -> None:
    meta = cs.get("metadata") or {}
    pack = db.query(CreditPack).filter_by(code=meta.get("pack_code")).one_or_none()
    amount = float(meta.get("credits") or (pack.credits if pack else 0))
    days = int(meta.get("validity_days") or (pack.validity_days if pack else 365))
    lot = credits.grant(db, ws, amount, source="pack", kind="pack_purchase",
                        description=f"{pack.name if pack else 'Credit'} pack", expires_at=utcnow() + timedelta(days=days),
                        grant_key=f"pack:{cs['id']}", ref_type="checkout", ref_id=cs["id"],
                        user_id=int(meta["user_id"]) if meta.get("user_id") else None)
    if not db.query(Payment).filter_by(stripe_id=cs["id"]).first():
        pi = cs.get("payment_intent")
        db.add(Payment(workspace_id=ws, kind="pack", stripe_id=cs["id"], payment_intent=pi if isinstance(pi, str) else None,
                       amount_pence=int(cs.get("amount_total") or 0), currency=cs.get("currency") or "gbp",
                       status="paid", description=f"{pack.name if pack else 'Credit'} pack",
                       pack_code=meta.get("pack_code"), credits=amount,
                       livemode=bool(cs["livemode"]) if "livemode" in cs else None))
    if lot:
        notify(db, ws, "Credits added", f"{amount:,.0f} credits from your {pack.name if pack else ''} pack.")
    db.commit()


def on_charge_refunded(db: Session, ch: dict) -> None:
    pi = ch.get("payment_intent")
    pay = db.query(Payment).filter_by(payment_intent=pi).first() if pi else None
    if pay is None:
        return
    refunded = int(ch.get("amount_refunded") or 0)
    pay.refunded_pence = refunded
    pay.status = "refunded" if refunded >= pay.amount_pence else "partially_refunded"
    if pay.kind == "pack" and pay.credits:
        lot = db.query(CreditLot).filter_by(grant_key=f"pack:{pay.stripe_id}").one_or_none()
        if lot:
            # Remove the refunded share of the pack, limited to what is still unused.
            target = pay.credits * refunded / max(1, pay.amount_pence)
            taken = credits.clawback(db, pay.workspace_id, lot, target - _clawed(db, lot), f"Refund of {pay.description}")
            notify(db, pay.workspace_id, "Pack refunded", f"{taken:,.0f} unused credits were removed.", "warning")
    audit(db, "billing.refund", "payment", pay.id, {"refunded_pence": refunded}, actor="stripe")
    db.commit()


def _clawed(db: Session, lot: CreditLot) -> float:
    from ..models import CreditEntry

    return sum(-e.delta for e in db.query(CreditEntry).filter_by(kind="clawback", ref_type="credit_lot", ref_id=lot.id))


HANDLED = {
    "checkout.session.completed", "checkout.session.async_payment_succeeded",
    "customer.subscription.created", "customer.subscription.updated", "customer.subscription.deleted",
    "customer.subscription.paused", "customer.subscription.resumed",
    "invoice.paid", "invoice.payment_failed", "charge.refunded",
}


def current_mode_payments(db: Session):
    """Filter for payments made in the Stripe mode in use now: once live, test payments are history only
    (kept in the database and the admin list, left out of customers' billing history and revenue)."""
    live = sg.mode(db) == "live"
    return Payment.livemode.is_(None) | (Payment.livemode == live)


def _reset_to_free(row: Subscription) -> None:
    row.plan_code, row.status, row.interval = "free", "free", "month"
    row.current_period_start = row.current_period_end = row.canceled_at = None
    row.cancel_at_period_end = False
    row.pending_plan_code = row.pending_interval = row.payment_failed_at = row.grace_until = None


def forget_stripe_ids(db: Session, old: str, new: str) -> dict:
    """The Stripe key changed between test and live mode: drop ids that only exist in the old mode.
    Payment history is kept. A paid plan bought in the old mode is not cancelled here: an admin decides."""
    from .app_settings import update_setting

    n = {"plans": 0, "packs": 0, "customers": 0, "active_paid": []}
    for p in db.query(Plan).all():
        if p.stripe_product_id or p.stripe_price_month_id or p.stripe_price_year_id:
            n["plans"] += 1
        p.stripe_product_id = p.stripe_price_month_id = p.stripe_price_year_id = None
        p.synced_month_pence = p.synced_year_pence = None
    for k in db.query(CreditPack).all():
        if k.stripe_product_id or k.stripe_price_id:
            n["packs"] += 1
        k.stripe_product_id = k.stripe_price_id = None
        k.synced_pence = None
    for row in db.query(Subscription).filter(Subscription.stripe_customer_id.isnot(None)
                                             | Subscription.stripe_subscription_id.isnot(None)).all():
        n["customers"] += 1
        if row.status in ("active", "trialing", "past_due") and row.plan_code != "free":
            n["active_paid"].append(row.workspace_id)
        else:
            _reset_to_free(row)  # an ended subscription from the old mode is not part of the account's history
        row.stripe_customer_id = row.stripe_subscription_id = row.stripe_price_id = row.stripe_schedule_id = None
    update_setting(db, "billing", {"portal_configuration_id": None})
    audit(db, "billing.stripe_mode_changed", "stripe", None, {"from": old, "to": new, **n})
    db.commit()
    log.warning("Stripe key changed %s -> %s: cleared %s", old, new, n)
    return n


def handle_event(db: Session, event: dict) -> str:
    """Apply one verified Stripe event exactly once."""
    eid, etype = event["id"], event["type"]
    if db.get(StripeEvent, eid):
        return "duplicate"
    if "livemode" in event and bool(event["livemode"]) != (sg.mode(db) == "live"):
        # e.g. a leftover test-mode endpoint still sending after the switch to live keys
        db.add(StripeEvent(id=eid, type=etype, created=ts(event.get("created")), status="ignored"))
        db.commit()
        return "ignored: other Stripe mode"
    if etype not in HANDLED:
        db.add(StripeEvent(id=eid, type=etype, created=ts(event.get("created")), status="ignored"))
        db.commit()
        return "ignored"
    obj = event["data"]["object"]
    if etype.startswith("checkout.session."):
        on_checkout_completed(db, obj)
    elif etype == "customer.subscription.deleted":
        sync_subscription(db, obj, deleted=True)
    elif etype.startswith("customer.subscription."):
        # Re-read from Stripe so out-of-order deliveries can't apply stale state.
        sync_subscription(db, sg.get(db).retrieve_subscription(obj["id"]))
    elif etype == "invoice.paid":
        on_invoice_paid(db, obj)
    elif etype == "invoice.payment_failed":
        on_invoice_failed(db, obj)
    elif etype == "charge.refunded":
        on_charge_refunded(db, obj)
    db.add(StripeEvent(id=eid, type=etype, created=ts(event.get("created")), status="processed",
                       workspace_id=_ws_for(db, obj)))
    db.commit()
    return "processed"


# ---------------------------------------------------------------- user actions
def _urls() -> tuple[str, str]:
    base = get_settings().frontend_origin.rstrip("/")
    return base, f"{base}/billing"


def ensure_customer(db: Session, ws: int, user: User) -> str:
    row = get_sub(db, ws)
    if row.stripe_customer_id:
        return row.stripe_customer_id
    wsp = db.get(Workspace, ws)
    cust = sg.get(db).create_customer({"email": user.email, "name": wsp.name if wsp else user.name,
                                       "metadata": {"workspace_id": str(ws)}})
    row.stripe_customer_id = cust["id"]
    db.commit()
    return cust["id"]


def start_checkout(db: Session, ws: int, user: User, plan_code: str, interval: str) -> dict:
    plan = db.query(Plan).filter_by(code=plan_code, active=True).one_or_none()
    if plan is None or plan.code == "free":
        raise BillingError("Choose a paid plan")
    if interval not in ("month", "year"):
        raise BillingError("interval must be month or year")
    price = plan.stripe_price_month_id if interval == "month" else plan.stripe_price_year_id
    if not price or not plans.plan_dict(plan)["stripe_ready"]:
        raise BillingError("This plan isn't available for purchase yet (an admin needs to sync prices to Stripe)")
    row = get_sub(db, ws)
    if row.stripe_subscription_id and row.status in LIVE:
        raise BillingError("You already have a subscription: change plan instead of checking out again")
    customer = ensure_customer(db, ws, user)
    base, billing_url = _urls()
    cs = sg.get(db).create_checkout({
        "mode": "subscription", "customer": customer, "client_reference_id": str(ws),
        "line_items": [{"price": price, "quantity": 1}],
        "metadata": {"workspace_id": str(ws), "kind": "subscription", "plan_code": plan.code, "interval": interval,
                     "user_id": str(user.id)},
        "subscription_data": {"metadata": {"workspace_id": str(ws), "plan_code": plan.code}},
        "allow_promotion_codes": True,
        "success_url": f"{billing_url}?checkout=success&session_id={{CHECKOUT_SESSION_ID}}",
        "cancel_url": f"{base}/pricing?checkout=cancelled",
    })
    audit(db, "billing.checkout_started", "workspace", ws, {"plan": plan.code, "interval": interval})
    db.commit()
    return {"url": cs["url"], "id": cs["id"]}


def buy_pack(db: Session, ws: int, user: User, pack_code: str) -> dict:
    pack = db.query(CreditPack).filter_by(code=pack_code, active=True).one_or_none()
    if pack is None:
        raise BillingError("Unknown credit pack")
    if not plans.pack_dict(pack)["stripe_ready"]:
        raise BillingError("This pack isn't available yet (an admin needs to sync prices to Stripe)")
    customer = ensure_customer(db, ws, user)
    _, billing_url = _urls()
    meta = {"workspace_id": str(ws), "kind": "pack", "pack_code": pack.code, "credits": str(pack.credits),
            "validity_days": str(pack.validity_days), "user_id": str(user.id)}
    cs = sg.get(db).create_checkout({
        "mode": "payment", "customer": customer, "client_reference_id": str(ws),
        "line_items": [{"price": pack.stripe_price_id, "quantity": 1}], "metadata": meta,
        "payment_intent_data": {"metadata": meta}, "invoice_creation": {"enabled": True},
        "success_url": f"{billing_url}?checkout=success&session_id={{CHECKOUT_SESSION_ID}}",
        "cancel_url": f"{billing_url}?checkout=cancelled",
    })
    return {"url": cs["url"], "id": cs["id"]}


def verify_checkout(db: Session, ws: int, session_id: str) -> dict:
    """After the redirect back from Checkout: fetch the session from Stripe (never trust the URL alone)."""
    cs = sg.get(db).retrieve_checkout(session_id)
    if _ws_for(db, cs) != ws:
        raise BillingError("This checkout belongs to another workspace")
    if cs.get("status") == "complete" and cs.get("payment_status") in ("paid", "no_payment_required"):
        on_checkout_completed(db, cs)
        return {"status": "complete"}
    return {"status": cs.get("status"), "payment_status": cs.get("payment_status")}


def _price_for(plan: Plan, interval: str) -> str:
    pid = plan.stripe_price_month_id if interval == "month" else plan.stripe_price_year_id
    if not pid:
        raise BillingError("That plan isn't synced to Stripe yet")
    return pid


def _rank(plan: Plan, interval: str) -> tuple:
    return plan.monthly_credits, 1 if interval == "year" else 0


def change_plan(db: Session, ws: int, plan_code: str, interval: str) -> dict:
    row = get_sub(db, ws)
    if not (row.stripe_subscription_id and row.status in ("active", "trialing")):
        raise BillingError("No active subscription to change. Choose a plan on the pricing page.")
    if row.status == "past_due":
        raise BillingError("Update your payment method before changing plan")
    new = db.query(Plan).filter_by(code=plan_code, active=True).one_or_none()
    if new is None:
        raise BillingError("Unknown plan")
    if new.code == "free":
        return cancel(db, ws)
    cur = plans.get_plan(db, row.plan_code)
    if new.code == cur.code and interval == row.interval:
        if row.pending_plan_code:
            return release_pending(db, ws)
        raise BillingError("You're already on this plan")
    gw = sg.get(db)
    sub_obj = gw.retrieve_subscription(row.stripe_subscription_id)
    item = _item(sub_obj)
    if row.cancel_at_period_end:
        gw.update_subscription(row.stripe_subscription_id, {"cancel_at_period_end": False})
    upgrade = _rank(new, interval) > _rank(cur, row.interval) and not (
        interval == "month" and row.interval == "year")
    if upgrade:
        if row.stripe_schedule_id:
            gw.release_schedule(row.stripe_schedule_id)
            row.stripe_schedule_id = None
        res = gw.update_subscription(row.stripe_subscription_id, {
            "items": [{"id": item["id"], "price": _price_for(new, interval)}],
            "proration_behavior": "always_invoice",
            "payment_behavior": "pending_if_incomplete",
            "metadata": {"workspace_id": str(ws), "plan_code": new.code},
        })
        if res.get("pending_update"):
            inv = gw.retrieve_invoice(res["latest_invoice"]) if isinstance(res.get("latest_invoice"), str) else {}
            return {"status": "payment_required", "invoice_url": inv.get("hosted_invoice_url"),
                    "message": "Your bank needs to confirm the upgrade payment. The plan changes once it's paid."}
        sync_subscription(db, res)
        audit(db, "billing.upgrade", "workspace", ws, {"from": cur.code, "to": new.code, "interval": interval})
        db.commit()
        return {"status": "upgraded", "plan": new.code}
    # downgrade or annual -> monthly: at the end of the paid period, via a subscription schedule
    sched_id = row.stripe_schedule_id or gw.create_schedule({"from_subscription": row.stripe_subscription_id})["id"]
    sched = gw.retrieve_schedule(sched_id)
    cur_phase = (sched.get("phases") or [{}])[0]
    gw.update_schedule(sched_id, {
        "end_behavior": "release",
        "phases": [
            {"items": [{"price": item["price"]["id"], "quantity": 1}], "start_date": cur_phase.get("start_date"),
             "end_date": int(row.current_period_end.replace(tzinfo=timezone.utc).timestamp()),
             "proration_behavior": "none"},
            {"items": [{"price": _price_for(new, interval), "quantity": 1}], "proration_behavior": "none",
             "metadata": {"workspace_id": str(ws), "plan_code": new.code}},
        ],
    })
    row.stripe_schedule_id, row.pending_plan_code, row.pending_interval = sched_id, new.code, interval
    row.cancel_at_period_end = False
    audit(db, "billing.downgrade_scheduled", "workspace", ws, {"from": cur.code, "to": new.code, "interval": interval})
    db.commit()
    return {"status": "scheduled", "plan": new.code, "effective_at": row.current_period_end.isoformat()}


def release_pending(db: Session, ws: int) -> dict:
    row = get_sub(db, ws)
    if row.stripe_schedule_id:
        sg.get(db).release_schedule(row.stripe_schedule_id)
    row.stripe_schedule_id = row.pending_plan_code = row.pending_interval = None
    db.commit()
    return {"status": "pending_change_cancelled"}


def cancel(db: Session, ws: int) -> dict:
    row = get_sub(db, ws)
    if not (row.stripe_subscription_id and row.status in LIVE):
        raise BillingError("No active subscription")
    gw = sg.get(db)
    if row.stripe_schedule_id:  # a schedule blocks cancel_at_period_end
        gw.release_schedule(row.stripe_schedule_id)
        row.stripe_schedule_id = row.pending_plan_code = row.pending_interval = None
    res = gw.update_subscription(row.stripe_subscription_id, {"cancel_at_period_end": True})
    sync_subscription(db, res)
    audit(db, "billing.cancel", "workspace", ws, {"ends": row.current_period_end.isoformat() if row.current_period_end else None})
    db.commit()
    return {"status": "cancel_scheduled", "ends_at": row.current_period_end.isoformat() if row.current_period_end else None}


def resume(db: Session, ws: int) -> dict:
    row = get_sub(db, ws)
    if not (row.stripe_subscription_id and row.cancel_at_period_end and row.status in LIVE):
        raise BillingError("Nothing to resume")
    sync_subscription(db, sg.get(db).update_subscription(row.stripe_subscription_id, {"cancel_at_period_end": False}))
    audit(db, "billing.resume", "workspace", ws)
    db.commit()
    return {"status": "resumed"}


def portal(db: Session, ws: int, user: User) -> dict:
    customer = ensure_customer(db, ws, user)
    _, billing_url = _urls()
    params = {"customer": customer, "return_url": billing_url}
    cfg = get_setting(db, "billing").get("portal_configuration_id")
    if cfg:
        params["configuration"] = cfg
    return {"url": sg.get(db).create_portal(params)["url"]}


# ---------------------------------------------------------------- catalogue sync (admin)
def sync_catalog(db: Session) -> dict:
    """Create/refresh Stripe products and prices for every plan and pack. Prices are immutable in Stripe:
    a changed amount creates a new price (moved onto the lookup key) and archives the old one; existing
    subscribers keep their old price until they change plan."""
    gw = sg.get(db)
    cur = get_setting(db, "billing")["currency"]
    created = []

    def price(product, amount, lookup, meta, recurring=None):
        p = {"product": product, "currency": cur, "unit_amount": int(amount), "lookup_key": lookup,
             "transfer_lookup_key": True, "tax_behavior": "inclusive", "metadata": meta}
        if recurring:
            p["recurring"] = {"interval": recurring}
        r = gw.create_price(p)
        created.append(lookup)
        return r["id"]

    for p in db.query(Plan).filter(Plan.price_month_pence > 0).all():
        meta = {"plan_code": p.code}
        if not p.stripe_product_id:
            p.stripe_product_id = gw.create_product({"name": f"Mindalgi {p.name}", "metadata": meta})["id"]
        else:
            gw.update_product(p.stripe_product_id, {"name": f"Mindalgi {p.name}", "active": bool(p.active)})
        for interval, amount_f, id_f, synced_f in (("month", "price_month_pence", "stripe_price_month_id", "synced_month_pence"),
                                                   ("year", "price_year_pence", "stripe_price_year_id", "synced_year_pence")):
            if getattr(p, id_f) and getattr(p, synced_f) == getattr(p, amount_f):
                continue
            old = getattr(p, id_f)
            setattr(p, id_f, price(p.stripe_product_id, getattr(p, amount_f), f"vm_{p.code}_{interval}",
                                   {**meta, "interval": interval}, interval))
            setattr(p, synced_f, getattr(p, amount_f))
            if old:
                gw.update_price(old, {"active": False})
    for k in db.query(CreditPack).all():
        meta = {"pack_code": k.code, "credits": str(k.credits)}
        if not k.stripe_product_id:
            k.stripe_product_id = gw.create_product({"name": f"Mindalgi {k.name}", "metadata": meta})["id"]
        else:
            gw.update_product(k.stripe_product_id, {"name": f"Mindalgi {k.name}", "active": bool(k.active)})
        if not (k.stripe_price_id and k.synced_pence == k.price_pence):
            old = k.stripe_price_id
            k.stripe_price_id = price(k.stripe_product_id, k.price_pence, f"vm_{k.code}", meta)
            k.synced_pence = k.price_pence
            if old:
                gw.update_price(old, {"active": False})
    db.commit()
    portal_id = _sync_portal(db, gw)
    audit(db, "billing.catalog_synced", "stripe", None, {"prices_created": created})
    db.commit()
    return {"prices_created": created, "portal_configuration_id": portal_id}


def _sync_portal(db: Session, gw) -> str:
    from .app_settings import update_setting

    products = [{"product": p.stripe_product_id, "prices": [p.stripe_price_month_id, p.stripe_price_year_id]}
                for p in db.query(Plan).filter(Plan.active.is_(True), Plan.price_month_pence > 0).order_by(Plan.sort)
                if p.stripe_product_id and p.stripe_price_month_id and p.stripe_price_year_id]
    _, billing_url = _urls()
    params = {
        "business_profile": {"headline": "Manage your Mindalgi subscription"},
        "default_return_url": billing_url,
        "features": {
            "customer_update": {"enabled": True, "allowed_updates": ["email", "address", "name", "tax_id"]},
            "invoice_history": {"enabled": True},
            "payment_method_update": {"enabled": True},
            "subscription_cancel": {"enabled": True, "mode": "at_period_end",
                                    "cancellation_reason": {"enabled": True, "options": [
                                        "too_expensive", "missing_features", "switched_service", "unused", "other"]}},
            "subscription_update": {"enabled": bool(products), "default_allowed_updates": ["price"],
                                    "proration_behavior": "always_invoice", "products": products,
                                    "schedule_at_period_end": {"conditions": [
                                        {"type": "decreasing_item_amount"}, {"type": "shortening_interval"}]}},
        },
    }
    if not products:
        params["features"]["subscription_update"] = {"enabled": False}
    cid = get_setting(db, "billing").get("portal_configuration_id")
    if cid:
        try:
            gw.update_portal_configuration(cid, params)
            return cid
        except sg.StripeError:
            pass
    cid = gw.create_portal_configuration(params)["id"]
    update_setting(db, "billing", {"portal_configuration_id": cid})
    return cid


# ---------------------------------------------------------------- views
def status_view(db: Session, ws: int) -> dict:
    row = get_sub(db, ws)
    plan = effective_plan(db, ws)
    bal = credits.balance(db, ws)
    row = get_sub(db, ws)
    seats_used = db.query(Membership).filter_by(workspace_id=ws).count()
    return {
        "plan": plans.plan_dict(plan), "subscribed_plan": row.plan_code, "status": row.status,
        "interval": row.interval if row.stripe_subscription_id else None,
        "current_period_end": row.current_period_end.isoformat() if row.current_period_end else None,
        "renews": bool(row.stripe_subscription_id and row.status in ("active", "trialing") and not row.cancel_at_period_end),
        "cancel_at_period_end": row.cancel_at_period_end,
        "pending_plan": row.pending_plan_code, "pending_interval": row.pending_interval,
        "payment_failed_at": row.payment_failed_at.isoformat() if row.payment_failed_at else None,
        "grace_until": row.grace_until.isoformat() if row.grace_until else None,
        "credit_cycle_start": row.credit_cycle_start.isoformat() if row.credit_cycle_start else None,
        "credit_cycle_end": row.credit_cycle_end.isoformat() if row.credit_cycle_end else None,
        "balance": bal, "buckets": credits.buckets(db, ws), "has_customer": bool(row.stripe_customer_id),
        "seats_used": seats_used, "stripe_mode": sg.mode(db),
    }
