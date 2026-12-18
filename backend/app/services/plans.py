"""Plan catalogue, credit pricing and unit economics.

Every plan includes every tool. Plans differ only in monthly credits, limits, priority, premium-model access
and seats. Credits are priced from the provider's list cost (`credits_per_usd`), so each paid call has a
known margin; `economics()` checks each plan's worst case (all credits spent on the most expensive provider).
"""
from __future__ import annotations

import math

from sqlalchemy.orm import Session

from ..db import SessionLocal
from ..models import CreditPack, Plan
from . import costs
from .app_settings import get_setting

# VAT-inclusive GBP. Annual = 10 x monthly (two months free).
DEFAULT_PLANS = [
    dict(code="free", name="Free", sort=0, tagline="Try every tool with a small monthly allowance.",
         price_month_pence=0, price_year_pence=0, monthly_credits=100, seats=1, tiktok_accounts=1, priority=0,
         premium_models=False, ai_video_seconds_month=10, max_clip_source_minutes=30, max_active_jobs=1,
         features=["Every studio tool included", "100 credits every month", "Standard AI models",
                   "Clip sources up to 30 min"]),
    dict(code="starter", name="Starter", sort=1, tagline="For a creator posting a few times a week.",
         price_month_pence=900, price_year_pence=9000, monthly_credits=600, seats=1, tiktok_accounts=1, priority=1,
         premium_models=False, ai_video_seconds_month=60, max_clip_source_minutes=60, max_active_jobs=2,
         features=["600 credits every month", "Up to 60 s of AI video a month", "Clip sources up to 60 min",
                   "Faster queue than Free"]),
    dict(code="creator_pro", name="Creator Pro", sort=2, highlight=True,
         tagline="Daily posting with premium AI video and voices.",
         price_month_pence=2400, price_year_pence=24000, monthly_credits=2000, seats=2, tiktok_accounts=3,
         priority=2, premium_models=True, ai_video_seconds_month=240, max_clip_source_minutes=180, max_active_jobs=4,
         features=["2,000 credits every month", "Premium models: Kling v3 Pro, Gen-4.5, ElevenLabs, Claude Opus",
                   "Up to 4 min of AI video a month", "2 seats, 3 TikTok accounts", "Priority processing"]),
    dict(code="studio", name="Studio", sort=3, tagline="Small teams producing for several accounts.",
         price_month_pence=5900, price_year_pence=59000, monthly_credits=5500, seats=5, tiktok_accounts=5,
         priority=3, premium_models=True, ai_video_seconds_month=600, max_clip_source_minutes=240, max_active_jobs=6,
         features=["5,500 credits every month", "Premium models", "Up to 10 min of AI video a month",
                   "5 seats with roles", "5 TikTok accounts", "Higher priority processing"]),
    dict(code="agency", name="Agency", sort=4, tagline="Agencies running many client accounts.",
         price_month_pence=14900, price_year_pence=149000, monthly_credits=15000, seats=15, tiktok_accounts=25,
         priority=4, premium_models=True, ai_video_seconds_month=1500, max_clip_source_minutes=480,
         max_active_jobs=10,
         features=["15,000 credits every month", "Premium models", "Up to 25 min of AI video a month",
                   "15 seats with roles", "25 TikTok accounts", "Top processing priority"]),
]

DEFAULT_PACKS = [
    dict(code="pack_500", name="500 credits", credits=500, price_pence=800, sort=0),
    dict(code="pack_1500", name="1,500 credits", credits=1500, price_pence=2000, sort=1),
    dict(code="pack_5000", name="5,000 credits", credits=5000, price_pence=5900, sort=2),
]

# Price keys / models that need a plan with premium_models.
PREMIUM_PRICE_KEYS = {"fal:kling-v3-pro-i2v", "fal:kling-v3-pro-t2v", "runway:gen4.5-t2v", "elevenlabs:tts"}
PREMIUM_LLMS = {"claude-opus-5-5", "claude-fable-5-2"}
STANDARD_LLM = "claude-sonnet-5-5"


def seed_defaults() -> None:
    db = SessionLocal()
    try:
        if not db.query(Plan).count():
            for p in DEFAULT_PLANS:
                db.add(Plan(**p))
        if not db.query(CreditPack).count():
            for p in DEFAULT_PACKS:
                db.add(CreditPack(**p))
        db.commit()
    finally:
        db.close()


def get_plan(db: Session, code: str | None) -> Plan:
    p = db.query(Plan).filter_by(code=code or "free").one_or_none()
    return p or db.query(Plan).filter_by(code="free").one()


def plan_dict(p: Plan) -> dict:
    return {k: getattr(p, k) for k in (
        "code", "name", "tagline", "sort", "active", "highlight", "price_month_pence", "price_year_pence",
        "monthly_credits", "seats", "tiktok_accounts", "priority", "premium_models", "ai_video_seconds_month",
        "max_clip_source_minutes", "max_active_jobs", "features")} | {
        "stripe_ready": bool(p.price_month_pence == 0 or (p.stripe_price_month_id and p.stripe_price_year_id
                                                          and p.synced_month_pence == p.price_month_pence
                                                          and p.synced_year_pence == p.price_year_pence))}


def pack_dict(p: CreditPack) -> dict:
    return {k: getattr(p, k) for k in ("code", "name", "credits", "price_pence", "validity_days", "active", "sort")} | {
        "stripe_ready": bool(p.stripe_price_id and p.synced_pence == p.price_pence)}


# ---------------------------------------------------------------- credit pricing
def credits_for_usd(db: Session, usd: float) -> float:
    """Credits for a paid provider call: list cost x credits_per_usd, rounded up to a whole credit."""
    if usd <= 0:
        return 0.0
    return float(max(1, math.ceil(usd * float(get_setting(db, "billing")["credits_per_usd"]) - 1e-9)))


def estimates(db: Session) -> list[dict]:
    """What common actions cost in credits, from the current provider price list."""
    b = get_setting(db, "billing")
    c = lambda usd: credits_for_usd(db, usd)  # noqa: E731
    mp, lp = costs.MEDIA_PRICES, costs.LLM_PRICES

    def llm(model, tin, tout):
        return c(tin / 1e6 * lp[model][0] + tout / 1e6 * lp[model][1])
    # last field: the provider that has to be set up for the row to be usable (None = runs on our own server)
    rows = [
        ("AI video", "5 s image-to-video, Runway Gen-4 Turbo", c(mp["runway:gen4_turbo-i2v"]["usd"] * 5), False, "runway"),
        ("AI video", "10 s text-to-video, Runway Gen-4.5", c(mp["runway:gen4.5-t2v"]["usd"] * 10), True, "runway"),
        ("AI video", "10 s video, Kling v3 Pro", c(mp["fal:kling-v3-pro-t2v"]["usd"] * 10), True, "fal"),
        ("Images", "1 keyframe, FLUX schnell (fal)", c(mp["fal:flux-schnell"]["usd"]), False, "fal"),
        ("Images", "1 keyframe, OpenAI gpt-image-1", c(mp["openai:gpt-image-1"]["usd"]), False, "openai"),
        ("Voice", "60 s voiceover (~900 chars), OpenAI TTS", c(mp["openai:tts"]["usd"] * 0.9), False, "openai"),
        ("Voice", "60 s voiceover, ElevenLabs", c(mp["elevenlabs:tts"]["usd"] * 0.9), True, "elevenlabs"),
        ("Voice", "Local Piper voice", 0, False, None),
        ("Writing", "Script with Claude Sonnet (typical)", llm("claude-sonnet-5-5", 1000, 5400), False, "claude"),
        ("Writing", "Script with Claude Opus (typical)", llm("claude-opus-5-5", 1000, 5400), True, "claude"),
        # Token counts measured on live calls (Dec 2026): ideas come 5 per call, ~3.1k tokens in and ~4.8k out each.
        ("Writing", "5 new ideas with Claude Sonnet", llm("claude-sonnet-5-5", 3100, 4800), False, "claude"),
        ("Writing", "30 ideas research cycle with Claude Sonnet", 6 * llm("claude-sonnet-5-5", 3100, 4800), False, "claude"),
        ("Clipping", "Analyse 1 minute of long-form video", b["analysis_per_source_minute"], False, None),
        ("Clipping", "Render a clip (per started minute)", b["render_per_output_minute"], False, None),
        ("Editing", "Render a video (per started minute)", b["render_per_output_minute"], False, None),
    ]
    from .media import availability
    live = set(availability(db)["providers"])
    return [{"group": g, "action": a, "credits": float(cr), "premium": prem, "available": need is None or need in live}
            for g, a, cr, prem, need in rows]


def economics(db: Session) -> list[dict]:
    """Worst-case margin per plan: every credit spent on the provider with the highest cost per credit."""
    b = get_setting(db, "billing")
    usd_per_credit = 1 / float(b["credits_per_usd"])  # list cost covered by one credit (paid providers)
    gbp_per_usd = float(b["gbp_per_usd"])
    out = []
    for p in db.query(Plan).order_by(Plan.sort).all():
        for interval, gross, months in (("month", p.price_month_pence, 1), ("year", p.price_year_pence, 12)):
            if gross <= 0:
                cost = p.monthly_credits * usd_per_credit * gbp_per_usd * months * 100
                out.append({"plan": p.code, "interval": interval, "net_pence": 0, "worst_cost_pence": round(cost),
                            "margin": None, "ok": cost <= 50, "note": "free plan: cost per user per month"})
                continue
            net = gross / (1 + float(b["vat_rate"]))
            net -= gross * float(b["card_fee_pct"]) + float(b["card_fee_fixed_pence"])
            cost = p.monthly_credits * months * usd_per_credit * gbp_per_usd * 100
            margin = (net - cost) / net if net > 0 else -1
            out.append({"plan": p.code, "interval": interval, "net_pence": round(net), "worst_cost_pence": round(cost),
                        "margin": round(margin, 3), "ok": margin >= float(b["min_gross_margin"]),
                        "revenue_per_credit_pence": round(net / (p.monthly_credits * months), 3)})
    for k in db.query(CreditPack).order_by(CreditPack.sort).all():
        net = k.price_pence / (1 + float(b["vat_rate"])) - k.price_pence * float(b["card_fee_pct"]) - float(
            b["card_fee_fixed_pence"])
        cost = k.credits * usd_per_credit * gbp_per_usd * 100
        margin = (net - cost) / net if net > 0 else -1
        out.append({"plan": k.code, "interval": "once", "net_pence": round(net), "worst_cost_pence": round(cost),
                    "margin": round(margin, 3), "ok": margin >= float(b["min_gross_margin"]),
                    "revenue_per_credit_pence": round(net / k.credits, 3)})
    return out


def check_plan_values(db: Session, values: dict, *, is_free: bool) -> None:
    """Reject unsafe plan settings: no unlimited allowances, no paid plan without a price."""
    for f in ("monthly_credits", "seats", "tiktok_accounts", "ai_video_seconds_month", "max_clip_source_minutes",
              "max_active_jobs"):
        if f in values:
            v = values[f]
            if v is None or not isinstance(v, (int, float)) or v < 0 or v >= 10_000_000:
                raise ValueError(f"{f} must be a finite, non-negative number (unlimited is not allowed)")
    if values.get("monthly_credits", 1) > 200_000:
        raise ValueError("monthly_credits above 200,000 needs a custom contract, not a self-serve plan")
    if not is_free:
        for f in ("price_month_pence", "price_year_pence"):
            if f in values and (values[f] is None or values[f] < 100):
                raise ValueError(f"{f}: paid plans need a price of at least £1")
