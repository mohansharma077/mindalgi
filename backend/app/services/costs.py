"""Cost estimation, budget enforcement and usage tracking.

Every paid call goes through `guard()` before it is made and `record()` after.
Prices are list prices at time of writing and are marked as estimates; verify on each
provider's pricing page. Claude token prices come from Anthropic's published table.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..models import UsageRecord, utcnow
from .app_settings import get_setting

# USD. LLM prices are per 1M tokens (input, output).
LLM_PRICES: dict[str, tuple[float, float]] = {
    "claude-opus-5-5": (4.00, 20.00),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-fable-5-2": (8.00, 40.00),
}

# Media unit prices (ESTIMATES - check provider pricing pages; you can override in code).
MEDIA_PRICES: dict[str, dict] = {
    "openai:gpt-image-1": {"unit": "image", "usd": 0.063, "note": "medium quality 1024x1536, estimate"},
    "cloudflare:flux-schnell": {"unit": "image", "usd": 0.0,
                                "note": "free daily allowance (refused, not billed, on the Workers Free plan; "
                                        "about $0.001 per image beyond it on Workers Paid)"},
    "replicate:flux-schnell": {"unit": "image", "usd": 0.003, "note": "estimate"},
    "replicate:flux-dev": {"unit": "image", "usd": 0.025, "note": "estimate"},
    "fal:flux-schnell": {"unit": "image", "usd": 0.006, "note": "estimate (~2MP portrait)"},
    "runway:gen4_turbo-i2v": {"unit": "second", "usd": 0.05, "note": "Gen-4 Turbo image-to-video, 5 credits/s at $0.01/credit (Runway pricing page)"},
    "runway:gen4.5-t2v": {"unit": "second", "usd": 0.12, "note": "Gen-4.5 text-to-video, 12 credits/s (Runway pricing page)"},
    "fal:kling-v3-pro-i2v": {"unit": "second", "usd": 0.14, "note": "Kling v3 Pro image-to-video (fal.ai pricing)"},
    "fal:kling-v3-pro-t2v": {"unit": "second", "usd": 0.14, "note": "Kling v3 Pro text-to-video (fal.ai pricing)"},
    "replicate:kling-i2v": {"unit": "second", "usd": 0.06, "note": "Kling image-to-video on Replicate, estimate (billed per 5/10 s clip)"},
    "openai:tts": {"unit": "1k_chars", "usd": 0.015, "note": "gpt-4o-mini-tts, estimate"},
    "elevenlabs:tts": {"unit": "1k_chars", "usd": 0.18, "note": "depends on plan, estimate"},
    "local": {"unit": "any", "usd": 0.0, "note": "runs on your machine"},
}


class BudgetExceeded(Exception):
    def __init__(self, message: str, estimate: float, remaining: float):
        super().__init__(message)
        self.estimate = estimate
        self.remaining = remaining


class ConfirmationRequired(Exception):
    def __init__(self, estimate: float, description: str, credits: float = 0.0):
        super().__init__(f"Estimated cost ${estimate:.4f} for {description} needs confirmation")
        self.estimate = estimate
        self.description = description
        self.credits = credits


class PlanLimit(Exception):
    """The workspace's plan doesn't include this (premium model, monthly AI-video seconds, job slots...)."""


def estimate_llm(model: str, input_tokens: int, output_tokens: int) -> float:
    pin, pout = LLM_PRICES.get(model, (4.0, 20.0))
    return input_tokens / 1e6 * pin + output_tokens / 1e6 * pout


def estimate_media(key: str, units: float) -> float:
    return MEDIA_PRICES.get(key, {"usd": 0.0})["usd"] * units


def _spent_since(db: Session, since: datetime, video_id: int | None = None) -> float:
    q = db.query(func.coalesce(func.sum(UsageRecord.cost_usd), 0.0)).filter(
        UsageRecord.at >= since, UsageRecord.mocked.is_(False))
    if video_id is not None:
        q = q.filter(UsageRecord.video_id == video_id)
    return float(q.scalar() or 0.0)


def spend_summary(db: Session) -> dict:
    now = utcnow()
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    month_start = day_start.replace(day=1)
    b = get_setting(db, "budget")
    today = _spent_since(db, day_start)
    month = _spent_since(db, month_start)
    by_provider = dict(
        db.query(UsageRecord.provider, func.sum(UsageRecord.cost_usd))
        .filter(UsageRecord.at >= month_start, UsageRecord.mocked.is_(False))
        .group_by(UsageRecord.provider).all()
    )
    daily = []
    for i in range(29, -1, -1):
        d0 = day_start - timedelta(days=i)
        d1 = d0 + timedelta(days=1)
        v = db.query(func.coalesce(func.sum(UsageRecord.cost_usd), 0.0)).filter(
            UsageRecord.at >= d0, UsageRecord.at < d1, UsageRecord.mocked.is_(False)).scalar()
        daily.append({"date": d0.date().isoformat(), "usd": round(float(v or 0), 4)})
    return {
        "today_usd": round(today, 4), "month_usd": round(month, 4),
        "daily_limit_usd": b["daily_limit_usd"], "monthly_limit_usd": b["monthly_limit_usd"],
        "per_video_limit_usd": b["per_video_limit_usd"],
        "remaining_today_usd": round(max(0.0, b["daily_limit_usd"] - today), 4),
        "remaining_month_usd": round(max(0.0, b["monthly_limit_usd"] - month), 4),
        "by_provider": {k: round(float(v or 0), 4) for k, v in by_provider.items()},
        "daily": daily,
        "calls_month": db.query(UsageRecord).filter(UsageRecord.at >= month_start).count(),
    }


def platform_spend(db: Session) -> dict:
    """Spend across every workspace against the operator's platform budget."""
    from .. import tenancy

    now = utcnow()
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    with tenancy.unscoped(db):
        today, month = _spent_since(db, day), _spent_since(db, day.replace(day=1))
    pb = get_setting(db, "platform_budget")
    return {"today_usd": round(today, 4), "month_usd": round(month, 4), **pb,
            "remaining_today_usd": round(max(0.0, pb["daily_limit_usd"] - today), 4),
            "remaining_month_usd": round(max(0.0, pb["monthly_limit_usd"] - month), 4)}


def guard(db: Session, estimate: float, description: str, *, confirmed: bool = False,
          video_id: int | None = None, price_key: str | None = None, ai_video_seconds: float = 0) -> None:
    """Raise if a paid call would exceed the plan, the credit wallet, any budget, or needs confirmation."""
    if estimate <= 0:
        return
    from .. import tenancy

    ws = tenancy.current(db)
    needed = 0.0
    if ws is not None:
        from . import billing, credits, plans

        from . import permissions

        plan = billing.effective_plan(db, ws)
        if price_key and (price_key in plans.PREMIUM_PRICE_KEYS or price_key in plans.PREMIUM_LLMS) \
                and not permissions.has_feature(db, ws, "premium_models"):
            raise PlanLimit(f"{description} uses a premium model, which isn't included in the {plan.name} plan. "
                            "Upgrade to Creator Pro or above.")
        if ai_video_seconds:
            used = ai_video_seconds_used(db, ws)
            if used + ai_video_seconds > plan.ai_video_seconds_month:
                raise PlanLimit(f"{description} would bring this month's AI video to {used + ai_video_seconds:g} s; "
                                f"the {plan.name} plan includes {plan.ai_video_seconds_month} s a month.")
        needed = plans.credits_for_usd(db, estimate)
        bal = credits.balance(db, ws)
        if needed > bal + 1e-9:
            raise credits.InsufficientCredits(needed, bal, description)
        permissions.require_quota(db, ws, "daily_credits", needed)
        ps = platform_spend(db)
        if not ps.get("allow_paid_calls", True) or estimate > ps["remaining_today_usd"] or estimate > ps["remaining_month_usd"]:
            raise BudgetExceeded("AI generation is paused platform-wide right now (capacity limit). Please try again later.",
                                 estimate, 0.0)
    b = get_setting(db, "budget")
    if not b.get("allow_paid_calls", True):
        raise BudgetExceeded("Paid API calls are disabled in Settings > Budget", estimate, 0.0)
    if ws is None:  # single-user/system mode: USD caps. In workspaces the credit wallet is the budget.
        s = spend_summary(db)
        if estimate > s["remaining_today_usd"]:
            raise BudgetExceeded(f"Daily budget would be exceeded ({description})", estimate, s["remaining_today_usd"])
        if estimate > s["remaining_month_usd"]:
            raise BudgetExceeded(f"Monthly budget would be exceeded ({description})", estimate, s["remaining_month_usd"])
    if video_id is not None:
        spent_video = _spent_since(db, datetime(2000, 1, 1), video_id=video_id)
        if spent_video + estimate > b["per_video_limit_usd"]:
            raise BudgetExceeded(f"Per-video budget would be exceeded ({description})", estimate,
                                 max(0.0, b["per_video_limit_usd"] - spent_video))
    if estimate > b["require_confirmation_above_usd"] and not confirmed:
        raise ConfirmationRequired(estimate, description, needed)


def ai_video_seconds_used(db: Session, ws: int) -> float:
    from . import billing

    sub = billing.get_sub(db, ws)
    since = sub.credit_cycle_start or (utcnow() - timedelta(days=30))
    return float(db.query(func.coalesce(func.sum(UsageRecord.output_units), 0.0)).filter(
        UsageRecord.unit_type == "second", UsageRecord.success.is_(True), UsageRecord.mocked.is_(False),
        UsageRecord.at >= since).scalar() or 0.0)


CREDIT_KIND = {"tts": "voice", "image": "image", "i2v": "ai_video", "t2v": "ai_video"}


def record(db: Session, *, provider: str, operation: str, cost_usd: float, model: str | None = None,
           input_units: float = 0, output_units: float = 0, unit_type: str = "tokens", mocked: bool = False,
           cached: bool = False, success: bool = True, error: str | None = None,
           idea_id: int | None = None, script_id: int | None = None, video_id: int | None = None) -> UsageRecord:
    rec = UsageRecord(provider=provider, model=model, operation=operation, input_units=input_units,
                      output_units=output_units, unit_type=unit_type, cost_usd=0.0 if mocked else cost_usd,
                      mocked=mocked, cached=cached, success=success, error=error,
                      idea_id=idea_id, script_id=script_id, video_id=video_id)
    db.add(rec)
    db.commit()
    from .. import tenancy

    if success and not mocked and cost_usd > 0 and tenancy.current(db) is not None:
        from . import credits, plans

        amount = plans.credits_for_usd(db, cost_usd)
        credits.charge(db, amount, CREDIT_KIND.get(operation, "llm"),
                       f"{operation} · {model or provider}"[:300], "usage_record", rec.id,
                       provider_cost_usd=cost_usd, allow_overdraft=True)
        rec.credits_charged = amount
        db.commit()
    return rec
