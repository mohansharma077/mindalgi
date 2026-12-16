"""Plans, checkout, subscription management, credit wallet, and the Stripe webhook."""
from __future__ import annotations

import logging
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import Ctx, billing_manager, current_ctx
from ..models import CreditPack, Payment, Plan, UsageRecord, utcnow
from ..services import billing, credits, media, plans
from ..services import stripe_gateway as sg

router = APIRouter(prefix="/api")
public = APIRouter(prefix="/api")
log = logging.getLogger("mindalgi.billing")


def _b(fn):
    try:
        return fn()
    except billing.BillingError as e:
        raise HTTPException(400, str(e)) from e
    except sg.StripeNotConfigured as e:
        raise HTTPException(503, str(e)) from e
    except sg.StripeError as e:
        raise HTTPException(502, f"Stripe: {e}") from e


RULES = [
    "Every plan includes every tool. Plans differ in monthly credits, limits, priority and premium models.",
    "Plan credits arrive at the start of each monthly credit cycle and expire at its end; they don't roll over.",
    "Annual plans are billed once a year and receive their credits every month.",
    "Credit packs never change your plan. Pack credits last 12 months, survive plan changes and cancellation.",
    "We always spend the credits that expire soonest first (plan credits before packs).",
    "Upgrades apply immediately: you pay the prorated difference and get the extra credits for the rest of the cycle.",
    "Downgrades and switching from annual to monthly take effect at the end of the period you've paid for.",
    "Cancelling keeps your plan and its credits until the end of the paid period; then you move to Free.",
    "If a renewal payment fails, your plan stays active for 7 days while we retry. No new credits until it's paid.",
    "Failed generations are refunded automatically. Prices include VAT.",
]


# ---------------------------------------------------------------- public
@public.get("/billing/plans")
def list_plans(db: Session = Depends(get_db)):
    return {"currency": "gbp",
            "plans": [plans.plan_dict(p) for p in db.query(Plan).filter_by(active=True).order_by(Plan.sort)],
            "packs": [plans.pack_dict(k) for k in db.query(CreditPack).filter_by(active=True).order_by(CreditPack.sort)],
            "estimates": plans.estimates(db), "rules": RULES, "stripe_mode": sg.mode(db),
            "available": media.availability(db)}


@public.post("/billing/webhook")
async def webhook(request: Request, db: Session = Depends(get_db)):
    """Stripe → us. Only signature-verified events change subscriptions or credits."""
    payload = await request.body()
    try:
        event = sg.verify_event(db, payload, request.headers.get("stripe-signature"))
    except sg.StripeNotConfigured as e:
        raise HTTPException(503, str(e)) from e
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    try:
        result = billing.handle_event(db, event)
    except Exception as e:  # noqa: BLE001 - tell Stripe to retry later
        db.rollback()
        log.exception("webhook %s (%s) failed", event.get("id"), event.get("type"))
        raise HTTPException(500, f"Processing failed: {type(e).__name__}") from e
    return {"received": True, "result": result}


# ---------------------------------------------------------------- signed in
@router.get("/billing/status")
def status(ctx: Ctx = Depends(current_ctx), db: Session = Depends(get_db)):
    return billing.status_view(db, ctx.ws) | {"can_manage": ctx.role in ("owner", "admin")}


@router.get("/billing/wallet")
def wallet(ctx: Ctx = Depends(current_ctx), db: Session = Depends(get_db), offset: int = 0):
    sub = billing.get_sub(db, ctx.ws)
    since = sub.credit_cycle_start or utcnow() - timedelta(days=30)
    plan = billing.effective_plan(db, ctx.ws)
    ai_secs = float(db.query(func.coalesce(func.sum(UsageRecord.output_units), 0.0)).filter(
        UsageRecord.unit_type == "second", UsageRecord.success.is_(True), UsageRecord.mocked.is_(False),
        UsageRecord.at >= since).scalar() or 0)
    return {"balance": credits.balance(db, ctx.ws), "lots": credits.lots(db, ctx.ws),
            "ledger": credits.ledger(db, ctx.ws, limit=50, offset=max(0, offset)),
            "cycle_usage": credits.usage_breakdown(db, ctx.ws, since), "cycle_start": since.isoformat(),
            "ai_video_seconds": {"used": round(ai_secs, 1), "limit": plan.ai_video_seconds_month},
            "estimates": plans.estimates(db), "premium_models": plan.premium_models, "rules": RULES}


@router.get("/billing/payments")
def payments(ctx: Ctx = Depends(billing_manager), db: Session = Depends(get_db)):
    rows = db.query(Payment).filter(Payment.workspace_id == ctx.ws, billing.current_mode_payments(db)) \
        .order_by(Payment.id.desc()).limit(100).all()
    return [{"id": p.id, "at": p.created_at.isoformat(), "kind": p.kind, "description": p.description,
             "amount_pence": p.amount_pence, "refunded_pence": p.refunded_pence, "currency": p.currency,
             "status": p.status, "invoice_url": p.invoice_url, "credits": p.credits} for p in rows]


class CheckoutBody(BaseModel):
    plan: str
    interval: str = "month"


@router.post("/billing/checkout")
def checkout(body: CheckoutBody, ctx: Ctx = Depends(billing_manager), db: Session = Depends(get_db)):
    return _b(lambda: billing.start_checkout(db, ctx.ws, ctx.user, body.plan, body.interval))


@router.post("/billing/packs/{code}/checkout")
def pack_checkout(code: str, ctx: Ctx = Depends(billing_manager), db: Session = Depends(get_db)):
    return _b(lambda: billing.buy_pack(db, ctx.ws, ctx.user, code))


class VerifyBody(BaseModel):
    session_id: str


@router.post("/billing/checkout/verify")
def verify(body: VerifyBody, ctx: Ctx = Depends(current_ctx), db: Session = Depends(get_db)):
    return _b(lambda: billing.verify_checkout(db, ctx.ws, body.session_id))


@router.post("/billing/change")
def change(body: CheckoutBody, ctx: Ctx = Depends(billing_manager), db: Session = Depends(get_db)):
    return _b(lambda: billing.change_plan(db, ctx.ws, body.plan, body.interval))


@router.post("/billing/cancel")
def cancel(ctx: Ctx = Depends(billing_manager), db: Session = Depends(get_db)):
    return _b(lambda: billing.cancel(db, ctx.ws))


@router.post("/billing/resume")
def resume(ctx: Ctx = Depends(billing_manager), db: Session = Depends(get_db)):
    return _b(lambda: billing.resume(db, ctx.ws))


@router.post("/billing/pending/cancel")
def cancel_pending(ctx: Ctx = Depends(billing_manager), db: Session = Depends(get_db)):
    return _b(lambda: billing.release_pending(db, ctx.ws))


@router.post("/billing/portal")
def portal(ctx: Ctx = Depends(billing_manager), db: Session = Depends(get_db)):
    return _b(lambda: billing.portal(db, ctx.ws, ctx.user))


# Kept for the Clipping Studio credit pill (older endpoint).
@router.get("/credits")
def credits_summary(ctx: Ctx = Depends(current_ctx), db: Session = Depends(get_db)):
    plan = billing.effective_plan(db, ctx.ws)
    b = plans.get_setting(db, "billing")
    return {"plan": plan.name, "balance": credits.balance(db, ctx.ws), "monthly_allowance": plan.monthly_credits,
            "rates": {k: b.get(k) for k in ("analysis_per_source_minute", "render_per_output_minute", "min_render_charge")}}
