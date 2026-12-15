"""Platform admin: plans and pricing, credit allowances, users, payments, provider costs and margins."""
from __future__ import annotations

import re
import secrets
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import platform_admin, platform_permission
from ..models import (AuditLog, AuthSession, Clip, CreditEntry, CreditPack, Invite, Job, Membership, Payment, Plan,
                      Publication, StripeEvent, Subscription, UsageRecord, User, Video, Workspace, utcnow)
from ..security import audit
from ..services import accounts, billing, costs, credits, integrations, permissions, plans
from ..services import email as mail
from ..services import stripe_gateway as sg
from ..services.app_settings import get_setting, update_setting

router = APIRouter(prefix="/api/admin", dependencies=[Depends(platform_admin)])

PLAN_FIELDS = {"name", "tagline", "sort", "active", "highlight", "price_month_pence", "price_year_pence",
               "monthly_credits", "seats", "tiktok_accounts", "priority", "premium_models", "ai_video_seconds_month",
               "max_clip_source_minutes", "max_active_jobs", "features", "entitlements", "limits"}
PACK_FIELDS = {"name", "credits", "price_pence", "validity_days", "active", "sort"}


def _gbp(usd: float, db: Session) -> float:
    return usd * float(get_setting(db, "billing")["gbp_per_usd"])


def _monthly_pence(p: Plan, interval: str) -> float:
    return p.price_month_pence if interval == "month" else p.price_year_pence / 12


# ---------------------------------------------------------------- overview
@router.get("/overview")
def overview(db: Session = Depends(get_db)):
    now = utcnow()
    since = now - timedelta(days=30)
    plan_map = {p.code: p for p in db.query(Plan).all()}
    subs = db.query(Subscription).all()  # revenue counts every sub Stripe still bills, even on a suspended workspace
    active = [s for s in subs if billing.is_paid_active(s)]
    live_ws = {w for (w,) in db.query(Workspace.id).filter(Workspace.is_active.is_(True))}
    live = [s for s in subs if s.workspace_id in live_ws]  # plan/status breakdowns: workspaces in use only
    mrr = sum(_monthly_pence(plan_map[s.plan_code], s.interval) for s in active if s.plan_code in plan_map)
    vat = float(get_setting(db, "billing")["vat_rate"])
    revenue = db.query(func.coalesce(func.sum(Payment.amount_pence - Payment.refunded_pence), 0)).filter(
        Payment.status.in_(["paid", "partially_refunded"]), Payment.created_at >= since,
        billing.current_mode_payments(db)).scalar() or 0
    cost_usd = float(db.query(func.coalesce(func.sum(UsageRecord.cost_usd), 0.0)).filter(
        UsageRecord.at >= since, UsageRecord.mocked.is_(False)).scalar() or 0)
    credits_used = -float(db.query(func.coalesce(func.sum(CreditEntry.delta), 0.0)).filter(
        CreditEntry.created_at >= since, CreditEntry.kind.in_(credits.USAGE_KINDS)).scalar() or 0)
    by_plan: dict[str, int] = {}
    for s in live:
        code = s.plan_code if billing.is_paid_active(s) else "free"
        by_plan[code] = by_plan.get(code, 0) + 1
    net_rev = revenue / (1 + vat)
    return {
        "users": db.query(User).filter(User.deleted_at.is_(None)).count(),
        "users_deleted": db.query(User).filter(User.deleted_at.is_not(None)).count(),
        "workspaces": len(live_ws), "workspaces_suspended": db.query(Workspace).count() - len(live_ws),
        "paying_workspaces": len(active), "by_plan": by_plan,
        "past_due": sum(1 for s in subs if s.status == "past_due"),
        "cancelling": sum(1 for s in active if s.cancel_at_period_end),
        "mrr_pence": round(mrr), "mrr_net_pence": round(mrr / (1 + vat)),
        "revenue_30d_pence": int(revenue), "revenue_30d_net_pence": round(net_rev),
        "provider_cost_30d_usd": round(cost_usd, 2), "provider_cost_30d_pence": round(_gbp(cost_usd, db) * 100),
        "gross_margin_30d": round((net_rev - _gbp(cost_usd, db) * 100) / net_rev, 3) if net_rev > 0 else None,
        "credits_used_30d": round(credits_used, 1),
        "stripe": {"mode": sg.mode(db), "configured": sg.configured(db), "webhook_secret": sg.webhook_configured(db),
                   "plans_synced": all(plans.plan_dict(p)["stripe_ready"] for p in plan_map.values() if p.active),
                   "last_event": _last_event(db)},
        "platform_spend": costs.platform_spend(db),
        "subscriptions": {
            "active": sum(1 for s in live if s.status in ("active", "trialing")),
            "past_due": sum(1 for s in live if s.status == "past_due"),
            "canceled": sum(1 for s in live if s.status == "canceled"),
            "free": sum(1 for s in live if not s.stripe_subscription_id or s.status in ("free", "none")),
        },
        "users_active": db.query(User).filter(User.is_active.is_(True), User.deleted_at.is_(None)).count(),
        "users_disabled": db.query(User).filter(User.is_active.is_(False), User.deleted_at.is_(None)).count(),
        "admins": db.query(User).filter(User.role == "ADMIN").count(),
        "new_users_30d": db.query(User).filter(User.created_at >= since, User.deleted_at.is_(None)).count(),
        "credits_used_all_time": round(-float(db.query(func.coalesce(func.sum(CreditEntry.delta), 0.0)).filter(
            CreditEntry.kind.in_(credits.USAGE_KINDS + ("refund",))).scalar() or 0), 1),
        "generation_30d": _generation(db, since),
        "system": _system(db),
    }


def _generation(db: Session, since) -> dict:
    by_kind = dict(db.query(CreditEntry.kind, func.count(CreditEntry.id)).filter(
        CreditEntry.created_at >= since, CreditEntry.delta < 0).group_by(CreditEntry.kind).all())
    ai_secs = float(db.query(func.coalesce(func.sum(UsageRecord.output_units), 0.0)).filter(
        UsageRecord.at >= since, UsageRecord.unit_type == "second", UsageRecord.success.is_(True),
        UsageRecord.mocked.is_(False)).scalar() or 0)
    return {
        "videos_rendered": db.query(Video).filter(Video.created_at >= since, Video.status.in_(["rendered", "published"])).count(),
        "videos_failed": db.query(Video).filter(Video.created_at >= since, Video.status == "failed").count(),
        "clips_rendered": db.query(Clip).filter(Clip.created_at >= since, Clip.status == "rendered").count(),
        "ai_video_seconds": round(ai_secs, 1),
        "ai_video_calls": by_kind.get("ai_video", 0), "image_calls": by_kind.get("image", 0),
        "voice_calls": by_kind.get("voice", 0), "llm_calls": by_kind.get("llm", 0),
        "clip_analyses": by_kind.get("analysis", 0),
        "publications": db.query(Publication).filter(Publication.created_at >= since).count(),
        "published": db.query(Publication).filter(Publication.created_at >= since, Publication.status == "published").count(),
    }


def _system(db: Session) -> dict:
    from .. import worker
    from ..config import get_settings

    day = utcnow() - timedelta(days=1)
    jobs = dict(db.query(Job.status, func.count(Job.id)).group_by(Job.status).all())
    url = get_settings().database_url
    size = None
    if url.startswith("sqlite:///"):
        import os
        try:
            size = round(os.path.getsize(url.removeprefix("sqlite:///")) / 1_048_576, 1)
        except OSError:
            pass
    return {"jobs": {"queued": jobs.get("queued", 0), "running": jobs.get("running", 0)},
            "jobs_failed_24h": db.query(Job).filter(Job.status == "failed", Job.created_at >= day).count(),
            "worker_running": bool(getattr(worker, "is_running", lambda: None)()),
            "database_mb": size, "webhook_errors_24h": db.query(StripeEvent).filter(
                StripeEvent.status == "error", StripeEvent.received_at >= day).count()}


def _last_event(db: Session):
    e = db.query(StripeEvent).order_by(StripeEvent.received_at.desc()).first()
    return {"id": e.id, "type": e.type, "at": e.received_at.isoformat(), "status": e.status} if e else None


# ---------------------------------------------------------------- plans & packs
@router.get("/plans")
def get_plans(db: Session = Depends(get_db)):
    return {"permissions": permissions.catalogue(),
            "plans": [plans.plan_dict(p) | {"entitlements": sorted(permissions.plan_features(p)),
                                            "limits": permissions.plan_limits(p),
                                            "stripe_product_id": p.stripe_product_id,
                                            "stripe_price_month_id": p.stripe_price_month_id,
                                            "stripe_price_year_id": p.stripe_price_year_id}
                      for p in db.query(Plan).order_by(Plan.sort)],
            "packs": [plans.pack_dict(k) | {"stripe_price_id": k.stripe_price_id}
                      for k in db.query(CreditPack).order_by(CreditPack.sort)],
            "economics": plans.economics(db), "config": get_setting(db, "billing"),
            "platform_budget": get_setting(db, "platform_budget"), "estimates": plans.estimates(db),
            "provider_prices": {"media": costs.MEDIA_PRICES, "llm": costs.LLM_PRICES}}


class PlanPatch(BaseModel):
    values: dict


@router.put("/plans/{code}")
def put_plan(code: str, body: PlanPatch, db: Session = Depends(get_db)):
    p = db.query(Plan).filter_by(code=code).one_or_none()
    if p is None:
        raise HTTPException(404, "Unknown plan")
    vals = {k: v for k, v in body.values.items() if k in PLAN_FIELDS}
    if isinstance(vals.get("limits"), dict):  # one "limits" object may carry column limits too (seats, credits...)
        vals["limits"] = dict(vals["limits"])
        for k in list(vals["limits"]):
            if permissions.LIMITS.get(k, {}).get("column"):
                vals.setdefault(k, vals["limits"].pop(k))
    if code == "free":
        vals.pop("price_month_pence", None)
        vals.pop("price_year_pence", None)
        if vals.get("active") is False:
            raise HTTPException(400, "The Free plan can't be deactivated (cancelled subscriptions fall back to it)")
    try:
        plans.check_plan_values(db, vals, is_free=code == "free")
        permissions.validate_plan_permissions(vals.get("entitlements"), vals.get("limits"))
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    if "limits" in vals:  # merge so editing one limit keeps the others
        vals["limits"] = {**permissions.plan_limits(p), **vals["limits"]}
        vals["limits"] = {k: vals["limits"][k] for k in permissions.JSON_LIMITS}
    if "entitlements" in vals:
        vals["entitlements"] = sorted(set(vals["entitlements"]) - {"premium_models"})
        if "premium_models" in body.values.get("entitlements", []) and "premium_models" not in vals:
            vals["premium_models"] = True
        elif "premium_models" not in vals:
            vals["premium_models"] = False
    for k, v in vals.items():
        setattr(p, k, v)
    audit(db, "admin.plan_update", "plan", code, vals)
    db.commit()
    return {"plan": plans.plan_dict(p), "needs_stripe_sync": not plans.plan_dict(p)["stripe_ready"],
            "economics": [e for e in plans.economics(db) if e["plan"] == code]}


class NewPlan(BaseModel):
    code: str
    name: str
    price_month_pence: int
    price_year_pence: int
    monthly_credits: int


@router.post("/plans")
def create_plan(body: NewPlan, db: Session = Depends(get_db)):
    code = body.code.strip().lower().replace(" ", "_")
    if not code.isidentifier() or db.query(Plan).filter_by(code=code).first():
        raise HTTPException(400, "Plan code must be unique, letters/numbers/underscores")
    vals = body.model_dump() | {"code": code}
    try:
        plans.check_plan_values(db, vals, is_free=False)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    p = Plan(**vals, sort=db.query(func.max(Plan.sort)).scalar() + 1, features=[])
    db.add(p)
    audit(db, "admin.plan_create", "plan", code, vals)
    db.commit()
    return plans.plan_dict(p)


@router.put("/packs/{code}")
def put_pack(code: str, body: PlanPatch, db: Session = Depends(get_db)):
    k = db.query(CreditPack).filter_by(code=code).one_or_none()
    if k is None:
        raise HTTPException(404, "Unknown pack")
    vals = {f: v for f, v in body.values.items() if f in PACK_FIELDS}
    if "credits" in vals and not (0 < int(vals["credits"]) <= 1_000_000):
        raise HTTPException(400, "credits must be between 1 and 1,000,000")
    if "price_pence" in vals and int(vals["price_pence"]) < 100:
        raise HTTPException(400, "Packs cost at least £1")
    if "validity_days" in vals and not (30 <= int(vals["validity_days"]) <= 730):
        raise HTTPException(400, "validity_days must be 30–730")
    for f, v in vals.items():
        setattr(k, f, v)
    audit(db, "admin.pack_update", "pack", code, vals)
    db.commit()
    return plans.pack_dict(k)


@router.post("/stripe/sync")
def stripe_sync(db: Session = Depends(get_db)):
    try:
        return billing.sync_catalog(db)
    except sg.StripeNotConfigured as e:
        raise HTTPException(503, str(e)) from e
    except sg.StripeError as e:
        raise HTTPException(502, f"Stripe: {e}") from e


class ConfigPatch(BaseModel):
    billing: dict | None = None
    platform_budget: dict | None = None


NUMERIC_CONFIG = {"credits_per_usd": (50, 5000), "gbp_per_usd": (0.3, 2), "vat_rate": (0, 0.5), "card_fee_pct": (0, 0.1),
                  "card_fee_fixed_pence": (0, 100), "min_gross_margin": (0, 0.95), "grace_days": (0, 30),
                  "analysis_per_source_minute": (0, 100), "render_per_output_minute": (0, 100),
                  "min_render_charge": (0, 100), "local_compute_usd_per_minute": (0, 1)}


@router.put("/config")
def put_config(body: ConfigPatch, db: Session = Depends(get_db)):
    if body.billing:
        vals = {}
        for k, v in body.billing.items():
            if k in NUMERIC_CONFIG:
                lo, hi = NUMERIC_CONFIG[k]
                if not isinstance(v, (int, float)) or not lo <= v <= hi:
                    raise HTTPException(400, f"{k} must be between {lo} and {hi}")
                vals[k] = v
            elif k == "public_signup":
                vals[k] = bool(v)
        update_setting(db, "billing", vals)
    if body.platform_budget:
        pb = {k: v for k, v in body.platform_budget.items() if k in ("daily_limit_usd", "monthly_limit_usd", "allow_paid_calls")}
        for k in ("daily_limit_usd", "monthly_limit_usd"):
            if k in pb and (not isinstance(pb[k], (int, float)) or pb[k] < 0):
                raise HTTPException(400, f"{k} must be a non-negative number")
        update_setting(db, "platform_budget", pb)
    return {"billing": get_setting(db, "billing"), "platform_budget": get_setting(db, "platform_budget"),
            "economics": plans.economics(db)}


# ---------------------------------------------------------------- users & workspaces
@router.get("/users")
def users(db: Session = Depends(get_db), q: str = ""):
    since = utcnow() - timedelta(days=30)
    cost_by_ws = dict(db.query(UsageRecord.workspace_id, func.sum(UsageRecord.cost_usd)).filter(
        UsageRecord.at >= since, UsageRecord.mocked.is_(False)).group_by(UsageRecord.workspace_id).all())
    rev_by_ws = dict(db.query(Payment.workspace_id, func.sum(Payment.amount_pence - Payment.refunded_pence)).filter(
        Payment.created_at >= since, Payment.status.in_(["paid", "partially_refunded"]),
        billing.current_mode_payments(db)).group_by(Payment.workspace_id).all())
    vat = float(get_setting(db, "billing")["vat_rate"])
    qry = db.query(User).filter(User.deleted_at.is_(None))
    if q:
        qry = qry.filter(User.email.contains(q.lower()))
    out = []
    for u in qry.order_by(User.id.desc()).limit(200).all():
        wss = []
        for m in db.query(Membership).filter_by(user_id=u.id).all():
            w = db.get(Workspace, m.workspace_id)
            sub = billing.get_sub(db, m.workspace_id)
            cost_p = _gbp(float(cost_by_ws.get(m.workspace_id) or 0), db) * 100
            rev_p = float(rev_by_ws.get(m.workspace_id) or 0) / (1 + vat)
            wss.append({"id": w.id, "name": w.name, "role": m.role, "active": w.is_active, "plan": sub.plan_code,
                        "status": sub.status, "interval": sub.interval if sub.stripe_subscription_id else None,
                        "balance": credits.balance(db, w.id) if m.role == "owner" else None,
                        "cost_30d_pence": round(cost_p), "net_revenue_30d_pence": round(rev_p),
                        "unprofitable": cost_p > rev_p and cost_p > 100,
                        "stripe_customer": sub.stripe_customer_id})
        out.append({"id": u.id, "email": u.email, "name": u.name, "is_admin": u.is_admin, "role": u.role,
                    "is_active": u.is_active, "email_verified": u.email_verified,
                    "created_at": u.created_at.isoformat(),
                    "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None, "workspaces": wss})
    return out


class UserPatch(BaseModel):
    is_active: bool | None = None
    role: str | None = None
    name: str | None = None
    email: str | None = None


def _user(db: Session, user_id: int) -> User:
    u = db.get(User, user_id)
    if u is None or u.deleted_at:
        raise HTTPException(404, "No such user")
    return u


@router.patch("/users/{user_id}")
def patch_user(user_id: int, body: UserPatch, db: Session = Depends(get_db),
               me: User = Depends(platform_permission("platform.users"))):
    u = _user(db, user_id)
    if u.id == me.id and (body.is_active is False or (body.role and body.role.upper() != "ADMIN")):
        raise HTTPException(400, "You can't disable yourself or remove your own admin role")
    changes = body.model_dump(exclude_none=True)
    if body.role is not None:
        permissions.require_role_permission(me, "platform.roles")
        try:
            accounts.set_platform_role(db, u, body.role, actor=f"admin:{me.id}")
        except accounts.AuthError as e:
            raise HTTPException(e.status, str(e)) from e
    if body.is_active is not None:
        if not body.is_active and u.is_admin and db.query(User).filter(
                User.role == "ADMIN", User.is_active.is_(True), User.id != u.id).count() == 0:
            raise HTTPException(409, "That is the last active admin")
        u.is_active = body.is_active
        if not body.is_active:
            db.query(AuthSession).filter_by(user_id=u.id).delete()  # signed out everywhere now
    if body.name is not None:
        u.name = body.name.strip()[:120]
    if body.email is not None:
        try:
            new = accounts.normalise_email(body.email)
        except accounts.AuthError as e:
            raise HTTPException(400, str(e)) from e
        if new != u.email and db.query(User).filter_by(email=new).first():
            raise HTTPException(409, "Another account already uses that email")
        u.email = new
    audit(db, "admin.user_update", "user", u.id, changes, actor=f"admin:{me.id}")
    db.commit()
    return {"ok": True}


class NewUser(BaseModel):
    email: str
    name: str = ""
    role: str = "USER"
    workspace_name: str | None = None
    mark_verified: bool = False  # the admin vouches for the address; otherwise a confirmation email is sent


@router.post("/users", status_code=201)
def create_user(body: NewUser, db: Session = Depends(get_db),
                me: User = Depends(platform_permission("platform.users"))):
    if body.role.upper() == "ADMIN":
        permissions.require_role_permission(me, "platform.roles")
    temp = secrets.token_urlsafe(12)
    try:
        u = accounts.create_account(db, email=body.email, password=temp, name=body.name, role=body.role,
                                    workspace_name=body.workspace_name, actor=f"admin:{me.id}",
                                    verified=body.mark_verified)
    except accounts.AuthError as e:
        raise HTTPException(e.status, str(e)) from e
    if body.mark_verified:
        audit(db, "admin.email_verified", "user", u.id, actor=f"admin:{me.id}")
        db.commit()
    note = "Shown once. Give it to them privately; they should change it after signing in."
    if not u.email_verified:
        try:
            accounts.send_verification(db, u)
            note += " A confirmation email was sent: they must open it before they can sign in."
        except (mail.EmailNotConfigured, mail.EmailSendError) as e:
            note += f" The confirmation email couldn't be sent ({e}); use “Mark verified” once you've confirmed the address."
    return {"id": u.id, "role": u.role, "email_verified": u.email_verified, "temporary_password": temp, "note": note}


@router.post("/users/{user_id}/verify-email")
def admin_verify_email(user_id: int, db: Session = Depends(get_db),
                       me: User = Depends(platform_permission("platform.users"))):
    """Mark an address as confirmed without the emailed link (e.g. you've confirmed it another way). Audited."""
    u = _user(db, user_id)
    accounts.mark_verified(db, u, actor=f"admin:{me.id}")
    return {"ok": True}


@router.post("/users/{user_id}/resend-verification")
def admin_resend_verification(user_id: int, db: Session = Depends(get_db),
                              me: User = Depends(platform_permission("platform.users"))):
    u = _user(db, user_id)
    if u.email_verified:
        raise HTTPException(400, "Their email is already confirmed")
    try:
        accounts.send_verification(db, u)
    except (mail.EmailNotConfigured, mail.EmailSendError) as e:
        raise HTTPException(503, str(e)) from e
    audit(db, "admin.verification_resent", "user", u.id, actor=f"admin:{me.id}")
    db.commit()
    return {"ok": True}


# ---------------------------------------------------------------- integrations & credentials (masked only)
@router.get("/integrations")
def list_integrations(db: Session = Depends(get_db), me: User = Depends(platform_permission("platform.integrations"))):
    return {"integrations": integrations.overview(db), "email_configured": mail.is_configured(db)}


class CredentialIn(BaseModel):
    value: str


@router.put("/integrations/credentials/{name}")
def put_integration_credential(name: str, body: CredentialIn, db: Session = Depends(get_db),
                               me: User = Depends(platform_permission("platform.integrations"))):
    """Add or rotate. The value is encrypted at rest and never returned: the reply has the masked hint only."""
    from ..security import KNOWN_CREDENTIALS, secret_status, set_secret

    if name not in KNOWN_CREDENTIALS:
        raise HTTPException(404, "Unknown credential")
    value = body.value.strip()
    if not (1 <= len(value) <= 4000) or any(ch in value for ch in "\r\n\x00"):
        raise HTTPException(400, "Paste the value on one line (no line breaks)")
    if name == "STRIPE_SECRET_KEY" and not re.fullmatch(r"(sk|rk)_(test|live)_[A-Za-z0-9]+", value):
        raise HTTPException(400, "That isn't a Stripe secret key. It starts with sk_live_ or rk_live_ (sk_test_ / "
                                 "rk_test_ for testing) and has no spaces: use the Copy button next to the key in Stripe")
    if name == "STRIPE_WEBHOOK_SECRET" and not re.fullmatch(r"whsec_[A-Za-z0-9+/=]+", value):
        raise HTTPException(400, "That isn't a webhook signing secret. It starts with whsec_: in Stripe open "
                                 "Developers → Webhooks → your endpoint → Signing secret → Reveal, then copy it")
    if name == "SMTP_PORT" and not value.isdigit():
        raise HTTPException(400, "The port is a number, e.g. 587")
    if name == "SMTP_SECURITY" and value.lower() not in ("starttls", "ssl", "none"):
        raise HTTPException(400, "Use starttls, ssl or none")
    if name in ("SMTP_FROM", "SMTP_REPLY_TO"):
        from email.utils import parseaddr

        addr = parseaddr(value)[1]
        if not re.fullmatch(r"[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+", addr or ""):
            raise HTTPException(400, "Enter an email address, e.g. you@gmail.com or Mindalgi <no-reply@yourdomain.com>")
    db.info["actor"] = f"admin:{me.id}"
    set_secret(db, name, value.lower() if name == "SMTP_SECURITY" else value)
    return next(c for c in secret_status(db) if c["name"] == name)


@router.delete("/integrations/credentials/{name}")
def delete_integration_credential(name: str, db: Session = Depends(get_db),
                                  me: User = Depends(platform_permission("platform.integrations"))):
    """Revoke here: removes the stored value. Also revoke the key in the provider's dashboard."""
    from ..security import KNOWN_CREDENTIALS, delete_secret

    if name not in KNOWN_CREDENTIALS:
        raise HTTPException(404, "Unknown credential")
    db.info["actor"] = f"admin:{me.id}"
    import os

    return {"deleted": delete_secret(db, name), "still_in_environment": bool(os.environ.get(name))}


@router.post("/integrations/{integration}/test")
def test_integration(integration: str, db: Session = Depends(get_db),
                     me: User = Depends(platform_permission("platform.integrations"))):
    from ..security import INTEGRATIONS

    if integration not in INTEGRATIONS:
        raise HTTPException(404, "Unknown integration")
    return integrations.test(db, integration, actor=f"admin:{me.id}")


class EnabledBody(BaseModel):
    enabled: bool


@router.patch("/integrations/{integration}")
def toggle_integration(integration: str, body: EnabledBody, db: Session = Depends(get_db),
                       me: User = Depends(platform_permission("platform.integrations"))):
    from ..security import INTEGRATIONS

    if integration not in INTEGRATIONS:
        raise HTTPException(404, "Unknown integration")
    integrations.set_enabled(db, integration, body.enabled, actor=f"admin:{me.id}")
    return {"ok": True, "enabled": body.enabled}


@router.delete("/users/{user_id}")
def delete_user(user_id: int, db: Session = Depends(get_db),
                me: User = Depends(platform_permission("platform.users"))):
    """Deletes the account: personal details are removed, sign-in is impossible, memberships end and the
    workspaces they own are suspended (content is kept for support/legal; delete it separately if required).
    Refused while one of their workspaces has a live paid subscription (cancel or refund it in Stripe first)."""
    u = _user(db, user_id)
    if u.id == me.id:
        raise HTTPException(400, "You can't delete your own account here")
    if u.is_admin and db.query(User).filter(User.role == "ADMIN", User.is_active.is_(True), User.id != u.id).count() == 0:
        raise HTTPException(409, "That is the last active admin")
    owned = db.query(Workspace).filter_by(owner_id=u.id).all()
    for w in owned:
        sub = billing.get_sub(db, w.id)
        if sub.stripe_subscription_id and sub.status in ("active", "trialing", "past_due"):
            raise HTTPException(409, f"Workspace “{w.name}” has a live {sub.plan_code} subscription. "
                                     "Cancel it first so they aren't charged again.")
    for w in owned:
        w.is_active = False
    db.query(Membership).filter_by(user_id=u.id).delete()
    db.query(AuthSession).filter_by(user_id=u.id).delete()
    db.query(Invite).filter(Invite.email == u.email, Invite.accepted_at.is_(None)).update({"revoked": True})
    u.email = f"deleted-{u.id}@deleted.invalid"
    u.name = ""
    u.password_hash = accounts.hash_password(secrets.token_urlsafe(32))
    u.is_active = False
    u.set_role("USER")
    u.deleted_at = utcnow()
    audit(db, "admin.user_delete", "user", u.id, {"suspended_workspaces": [w.id for w in owned]},
          actor=f"admin:{me.id}")
    db.commit()
    return {"ok": True, "suspended_workspaces": [w.id for w in owned]}


@router.get("/users/{user_id}")
def user_detail(user_id: int, db: Session = Depends(get_db)):
    u = _user(db, user_id)
    ws_ids = [m.workspace_id for m in db.query(Membership).filter_by(user_id=u.id)]
    logs = db.query(AuditLog).filter((AuditLog.actor.in_([f"user:{u.id}", f"admin:{u.id}"]))
                                     | ((AuditLog.entity == "user") & (AuditLog.entity_id == str(u.id)))) \
        .order_by(AuditLog.id.desc()).limit(100).all()
    return {"id": u.id, "email": u.email, "name": u.name, "role": u.role, "is_active": u.is_active,
            "created_at": u.created_at.isoformat(), "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None,
            "sessions": db.query(AuthSession).filter(AuthSession.user_id == u.id, AuthSession.expires_at > utcnow()).count(),
            "workspaces": [{"id": w, "permissions": permissions.summary(db, u, w, accounts.role_in(db, u, w) or "viewer")}
                           for w in ws_ids],
            "activity": [_log(a) for a in logs]}


def _log(a: AuditLog) -> dict:
    return {"id": a.id, "at": a.at.isoformat(), "actor": a.actor, "action": a.action, "entity": a.entity,
            "entity_id": a.entity_id, "workspace_id": a.workspace_id, "details": a.details}


@router.get("/activity")
def activity(db: Session = Depends(get_db), workspace_id: int | None = None, user_id: int | None = None,
             action: str = "", admin_only: bool = False, before_id: int | None = None, limit: int = 100):
    """Platform-wide activity and audit log (support and security). Newest first, paged by before_id."""
    q = db.query(AuditLog)
    if workspace_id is not None:
        q = q.filter(AuditLog.workspace_id == workspace_id)
    if user_id is not None:
        q = q.filter(AuditLog.actor.in_([f"user:{user_id}", f"admin:{user_id}"]))
    if action:
        q = q.filter(AuditLog.action.startswith(action))
    if admin_only:
        q = q.filter(AuditLog.actor.startswith("admin:") | AuditLog.action.startswith("admin."))
    if before_id:
        q = q.filter(AuditLog.id < before_id)
    rows = q.order_by(AuditLog.id.desc()).limit(max(1, min(limit, 500))).all()
    return [_log(a) for a in rows]


@router.get("/permissions")
def permission_catalogue():
    return permissions.catalogue()


@router.post("/users/{user_id}/reset-password")
def reset_password(user_id: int, db: Session = Depends(get_db), me: User = Depends(platform_admin)):
    u = db.get(User, user_id)
    if u is None:
        raise HTTPException(404)
    temp = secrets.token_urlsafe(12)
    u.password_hash = accounts.hash_password(temp)
    db.query(AuthSession).filter_by(user_id=u.id).delete()
    audit(db, "admin.password_reset", "user", u.id, actor=f"admin:{me.id}")
    db.commit()
    return {"temporary_password": temp,
            "note": "Shown once. Give it to the user privately; they should change it after signing in."}


class GrantBody(BaseModel):
    credits: float
    reason: str
    expires_days: int | None = 90


@router.post("/workspaces/{ws_id}/grant")
def grant(ws_id: int, body: GrantBody, db: Session = Depends(get_db), me: User = Depends(platform_admin)):
    if db.get(Workspace, ws_id) is None:
        raise HTTPException(404)
    if not (0 < body.credits <= 100_000) or len(body.reason.strip()) < 3:
        raise HTTPException(400, "Give 1–100,000 credits and a reason")
    credits.grant(db, ws_id, body.credits, source="admin", kind="admin_grant",
                  description=f"Granted by admin: {body.reason.strip()[:200]}",
                  expires_at=utcnow() + timedelta(days=body.expires_days) if body.expires_days else None,
                  user_id=me.id)
    audit(db, "admin.credit_grant", "workspace", ws_id, {"credits": body.credits, "reason": body.reason},
          actor=f"admin:{me.id}")
    db.commit()
    return {"balance": credits.balance(db, ws_id)}


class AdjustBody(BaseModel):
    delta: float
    reason: str


@router.post("/workspaces/{ws_id}/credits")
def adjust_credits(ws_id: int, body: AdjustBody, db: Session = Depends(get_db),
                   me: User = Depends(platform_permission("platform.credits"))):
    """Add (positive) or remove (negative) credits, with a reason kept in the ledger and audit log."""
    if db.get(Workspace, ws_id) is None:
        raise HTTPException(404)
    if not (0 < abs(body.delta) <= 100_000) or len(body.reason.strip()) < 3:
        raise HTTPException(400, "Give a non-zero amount up to 100,000 credits and a reason")
    reason = body.reason.strip()[:200]
    if body.delta > 0:
        credits.grant(db, ws_id, body.delta, source="admin", kind="admin_grant",
                      description=f"Added by admin: {reason}", expires_at=utcnow() + timedelta(days=90), user_id=me.id)
    else:
        bal = credits.balance(db, ws_id)
        if -body.delta > bal + 1e-9:
            raise HTTPException(400, f"They only have {bal:g} credits")
        credits.charge(db, -body.delta, "admin_deduct", f"Removed by admin: {reason}", "admin", me.id,
                       workspace_id=ws_id, user_id=me.id, enforce_limits=False)
    audit(db, "admin.credit_adjust", "workspace", ws_id, {"delta": body.delta, "reason": reason}, actor=f"admin:{me.id}")
    db.commit()
    return {"balance": credits.balance(db, ws_id)}


class SuspendBody(BaseModel):
    active: bool


@router.post("/workspaces/{ws_id}/active")
def set_workspace_active(ws_id: int, body: SuspendBody, db: Session = Depends(get_db), me: User = Depends(platform_admin)):
    w = db.get(Workspace, ws_id)
    if w is None:
        raise HTTPException(404)
    w.is_active = body.active
    audit(db, "admin.workspace_active", "workspace", ws_id, {"active": body.active}, actor=f"admin:{me.id}")
    db.commit()
    return {"ok": True, "note": None if body.active else "Suspended. Their Stripe subscription is unchanged: cancel or refund it in Stripe if needed."}


@router.get("/workspaces/{ws_id}/ledger")
def ws_ledger(ws_id: int, db: Session = Depends(get_db)):
    return {"balance": credits.balance(db, ws_id), "lots": credits.lots(db, ws_id),
            "ledger": credits.ledger(db, ws_id, limit=200), "status": billing.status_view(db, ws_id)}


# ---------------------------------------------------------------- payments & usage costs
@router.get("/payments")
def payments(db: Session = Depends(get_db)):
    rows = db.query(Payment).order_by(Payment.id.desc()).limit(300).all()
    names = {w.id: w.name for w in db.query(Workspace).all()}
    return [{"id": p.id, "at": p.created_at.isoformat(), "workspace": names.get(p.workspace_id), "workspace_id": p.workspace_id,
             "kind": p.kind, "description": p.description, "amount_pence": p.amount_pence,
             "refunded_pence": p.refunded_pence, "status": p.status, "stripe_id": p.stripe_id,
             "invoice_url": p.invoice_url, "test": p.livemode is False} for p in rows]


@router.get("/usage")
def usage(db: Session = Depends(get_db), days: int = 30):
    since = utcnow() - timedelta(days=max(1, min(days, 365)))
    names = {w.id: w.name for w in db.query(Workspace).all()}
    by_provider = db.query(UsageRecord.provider, UsageRecord.model, func.count(UsageRecord.id),
                           func.sum(UsageRecord.cost_usd), func.sum(UsageRecord.credits_charged)).filter(
        UsageRecord.at >= since, UsageRecord.mocked.is_(False), UsageRecord.success.is_(True)) \
        .group_by(UsageRecord.provider, UsageRecord.model).all()
    rate = 1 / float(get_setting(db, "billing")["credits_per_usd"])
    by_ws = db.query(UsageRecord.workspace_id, func.sum(UsageRecord.cost_usd), func.sum(UsageRecord.credits_charged)).filter(
        UsageRecord.at >= since, UsageRecord.mocked.is_(False)).group_by(UsageRecord.workspace_id).all()
    local = db.query(CreditEntry.kind, func.sum(CreditEntry.delta)).filter(
        CreditEntry.created_at >= since, CreditEntry.kind.in_(["analysis", "clip_render", "video_render"])) \
        .group_by(CreditEntry.kind).all()
    return {
        "since": since.isoformat(),
        "providers": [{"provider": p, "model": m, "calls": n, "cost_usd": round(float(c or 0), 4),
                       "credits": round(float(cr or 0), 1),
                       "credit_value_usd": round(float(cr or 0) * rate, 4)} for p, m, n, c, cr in by_provider],
        "workspaces": sorted([{"workspace_id": w, "name": names.get(w, "(none)"), "cost_usd": round(float(c or 0), 4),
                               "credits": round(float(cr or 0), 1)} for w, c, cr in by_ws], key=lambda r: -r["cost_usd"]),
        "local_processing": [{"kind": k, "credits": round(-float(v or 0), 1)} for k, v in local],
        "failed_calls": db.query(UsageRecord).filter(UsageRecord.at >= since, UsageRecord.success.is_(False)).count(),
    }


@router.get("/events")
def events(db: Session = Depends(get_db)):
    return [{"id": e.id, "type": e.type, "status": e.status, "workspace_id": e.workspace_id,
             "received_at": e.received_at.isoformat(), "error": e.error}
            for e in db.query(StripeEvent).order_by(StripeEvent.received_at.desc()).limit(100)]
