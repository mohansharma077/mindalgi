"""Central permission service. Four separate ideas, each defined once here:

* **Role** (who the person is): platform roles ADMIN / USER on `User.role`, plus a per-workspace role
  (owner / admin / editor / viewer) on `Membership.role`.
* **Plan** (what they pay for): `Plan` rows, editable by admins.
* **Permissions** (what they may do): role permissions + the features and limits their plan grants.
* **Credits** (how much usage is left): services/credits.py. Limits here cap *how fast / how much* can be
  used regardless of credits, so a big credit pack can't turn into unlimited expensive generation.

Every studio request passes `authorize_request` (deps.studio_access). Endpoints that create costly work also
call `require_quota` before doing it. To add a feature or limit: add it to FEATURES/LIMITS and, for a feature,
map its routes in FEATURE_ROUTES. Plans pick it up from the defaults or from the admin dashboard.
"""
from __future__ import annotations

import os
import re
from datetime import datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..models import Asset, ClipProject, CreditEntry, Job, Plan, Publication, User, Video, utcnow
from .costs import PlanLimit

# ---------------------------------------------------------------- roles
PLATFORM_ROLES = ("ADMIN", "USER")
PLATFORM_PERMISSIONS = {
    "platform.dashboard": "Open the admin dashboard and platform analytics",
    "platform.users": "View, create, edit, suspend, activate and delete user accounts",
    "platform.roles": "Grant or remove the ADMIN role",
    "platform.plans": "Manage plans, prices, features and limits",
    "platform.credits": "Add or remove credits for any workspace",
    "platform.settings": "Change platform-wide settings, budgets and credit pricing",
    "platform.integrations": "Manage API keys and integrations (Stripe, TikTok, AI providers)",
    "platform.audit": "Read activity and audit logs for every workspace",
}
ROLE_PERMISSIONS: dict[str, set[str]] = {
    "ADMIN": set(PLATFORM_PERMISSIONS),
    "USER": set(),
}
WORKSPACE_PERMISSIONS: dict[str, set[str]] = {
    "owner": {"content.read", "content.write", "billing.manage", "team.manage", "workspace.manage"},
    "admin": {"content.read", "content.write", "billing.manage", "team.manage", "workspace.manage"},
    "editor": {"content.read", "content.write"},
    "viewer": {"content.read"},
}


def role_can(user: User | None, permission: str) -> bool:
    return bool(user and user.is_active and permission in ROLE_PERMISSIONS.get(user.role or "USER", set()))


def require_role_permission(user: User | None, permission: str) -> None:
    if not role_can(user, permission):
        raise HTTPException(403, "Platform admins only")


def workspace_can(ws_role: str | None, permission: str) -> bool:
    return permission in WORKSPACE_PERMISSIONS.get(ws_role or "", set())


# ---------------------------------------------------------------- features
FEATURES: dict[str, dict] = {
    "ideas": {"label": "Content ideas & trend research", "core": True},
    "scripts": {"label": "Scriptwriting", "core": True},
    "ai_video": {"label": "AI video, animation & voiceovers", "core": True},
    "ai_images": {"label": "AI image generation", "core": True},
    "editor": {"label": "Video editor & media library", "core": True},
    "clipping": {"label": "AI clipping", "core": True},
    "clipping_live": {"label": "Live stream clipping", "core": False},
    "clipping_brand": {"label": "Logo overlay on clips", "core": False},
    "publishing": {"label": "TikTok publishing (with approval)", "core": True},
    "analytics": {"label": "Analytics & AI strategy", "core": True},
    "community": {"label": "Comment triage & reply drafts", "core": True},
    "auto_publish": {"label": "Automatic publishing without per-post approval", "core": False},
    "premium_models": {"label": "Premium AI models (Kling, Gen-4.5, ElevenLabs, Opus)", "core": False},
}
CORE = [k for k, v in FEATURES.items() if v["core"]]
DEFAULT_ENTITLEMENTS: dict[str, list[str]] = {
    "free": CORE,
    "starter": CORE + ["auto_publish", "clipping_live", "clipping_brand"],
    "creator_pro": CORE + ["auto_publish", "premium_models", "clipping_live", "clipping_brand"],
    "studio": CORE + ["auto_publish", "premium_models", "clipping_live", "clipping_brand"],
    "agency": CORE + ["auto_publish", "premium_models", "clipping_live", "clipping_brand"],
}

# Studio routes that create or change things, by feature. (method regex, path-template regex, feature)
FEATURE_ROUTES: list[tuple[str, str, str]] = [
    (r".*", r"^/api/research/", "ideas"),
    (r".*", r"^/api/ideas/\{idea_id\}/(scripts|approaches)$", "scripts"),
    (r".*", r"^/api/ideas", "ideas"),
    (r".*", r"^/api/scripts/\{script_id\}/(storyboard|render)", "ai_video"),
    (r".*", r"^/api/scripts/\{script_id\}/scenes/", "ai_images"),
    (r".*", r"^/api/scripts", "scripts"),
    (r".*", r"^/api/assets/generate-image$", "ai_images"),
    (r".*", r"^/api/(assets|videos)", "editor"),
    (r".*", r"^/api/clipping/live$", "clipping_live"),
    (r".*", r"^/api/clipping/projects/\{pid\}/live/", "clipping_live"),
    (r"^(POST|PUT|PATCH|DELETE)$", r"^/api/clipping/brand", "clipping_brand"),
    (r".*", r"^/api/clipping/", "clipping"),
    (r".*", r"^/api/series", "ai_video"),
    (r".*", r"^/api/(tiktok|publications|calendar)", "publishing"),
    (r".*", r"^/api/(analytics|strategy)", "analytics"),
    (r".*", r"^/api/comments", "community"),
]
_ROUTES = [(re.compile(m), re.compile(p), f) for m, p, f in FEATURE_ROUTES]

# ---------------------------------------------------------------- limits
# Limits stored as Plan columns (legacy) and in Plan.limits (JSON). All must be finite numbers.
LIMITS: dict[str, dict] = {
    "monthly_credits": {"label": "AI credits per month", "unit": "credits", "column": True},
    "daily_credits": {"label": "Credits usable per day", "unit": "credits", "period": "day"},
    "ai_video_seconds_month": {"label": "AI video per month", "unit": "seconds", "column": True, "period": "cycle"},
    "renders_per_month": {"label": "Video & clip renders per month", "unit": "renders", "period": "cycle"},
    "clip_projects_per_month": {"label": "New clipping sources per month", "unit": "sources", "period": "cycle"},
    "max_clip_source_minutes": {"label": "Longest clipping source", "unit": "minutes", "column": True},
    "publishes_per_day": {"label": "TikTok posts scheduled per day", "unit": "posts", "period": "day"},
    "storage_mb": {"label": "Media storage", "unit": "MB"},
    "max_active_jobs": {"label": "Jobs processed at once", "unit": "jobs", "column": True},
    "seats": {"label": "Team members", "unit": "seats", "column": True},
    "tiktok_accounts": {"label": "Connected TikTok accounts", "unit": "accounts", "column": True},
}
JSON_LIMITS = [k for k, v in LIMITS.items() if not v.get("column")]
DEFAULT_LIMITS: dict[str, dict[str, int]] = {
    "free": {"daily_credits": 50, "renders_per_month": 10, "clip_projects_per_month": 3, "publishes_per_day": 3,
             "storage_mb": 2_048},
    "starter": {"daily_credits": 400, "renders_per_month": 60, "clip_projects_per_month": 15,
                "publishes_per_day": 10, "storage_mb": 20_480},
    "creator_pro": {"daily_credits": 1_000, "renders_per_month": 200, "clip_projects_per_month": 50,
                    "publishes_per_day": 25, "storage_mb": 102_400},
    "studio": {"daily_credits": 2_500, "renders_per_month": 600, "clip_projects_per_month": 150,
               "publishes_per_day": 60, "storage_mb": 307_200},
    "agency": {"daily_credits": 6_000, "renders_per_month": 2_000, "clip_projects_per_month": 500,
               "publishes_per_day": 200, "storage_mb": 1_024_000},
}
_FALLBACK_LIMITS = DEFAULT_LIMITS["free"]


def plan_features(plan: Plan) -> set[str]:
    feats = set(plan.entitlements if plan.entitlements is not None else DEFAULT_ENTITLEMENTS.get(plan.code, CORE))
    feats.discard("premium_models")
    if plan.premium_models:  # the column stays the single source for premium access
        feats.add("premium_models")
    return {f for f in feats if f in FEATURES}


def plan_limits(plan: Plan) -> dict[str, float]:
    base = DEFAULT_LIMITS.get(plan.code, _FALLBACK_LIMITS)
    extra = plan.limits or {}
    out = {k: getattr(plan, k) for k, v in LIMITS.items() if v.get("column")}
    out |= {k: extra.get(k, base.get(k, _FALLBACK_LIMITS[k])) for k in JSON_LIMITS}
    return out


def validate_plan_permissions(entitlements: list | None, limits: dict | None) -> None:
    """Admin input check: known keys only, finite non-negative limits (nothing unlimited)."""
    if entitlements is not None:
        if not isinstance(entitlements, list) or any(f not in FEATURES for f in entitlements):
            raise ValueError(f"Unknown feature. Known features: {', '.join(FEATURES)}")
    if limits is not None:
        if not isinstance(limits, dict):
            raise ValueError("limits must be an object")
        for k, v in limits.items():
            if k not in JSON_LIMITS:
                raise ValueError(f"Unknown limit {k}. Editable limits: {', '.join(JSON_LIMITS)}")
            if not isinstance(v, (int, float)) or isinstance(v, bool) or v < 0 or v >= 10_000_000:
                raise ValueError(f"{k} must be a finite, non-negative number (unlimited is not allowed)")


# ---------------------------------------------------------------- per-workspace checks
def _plan(db: Session, ws: int) -> Plan:
    from .billing import effective_plan

    return effective_plan(db, ws)  # expired / unpaid subscriptions resolve to Free here


def has_feature(db: Session, ws: int | None, feature: str) -> bool:
    if ws is None:
        return True  # system / scheduler work outside any workspace
    return feature in plan_features(_plan(db, ws))


def require_feature(db: Session, ws: int | None, feature: str) -> None:
    if not has_feature(db, ws, feature):
        plan = _plan(db, ws)
        raise PlanLimit(f"{FEATURES[feature]['label']} isn't included in the {plan.name} plan. Upgrade to use it.")


def _day_start() -> datetime:
    return utcnow().replace(hour=0, minute=0, second=0, microsecond=0)


def _cycle_start(db: Session, ws: int) -> datetime:
    from .billing import get_sub

    sub = get_sub(db, ws)
    return sub.credit_cycle_start or utcnow() - timedelta(days=30)


def _file_mb(path: str | None) -> float:
    from .media import abs_path

    try:
        return os.path.getsize(abs_path(path)) / 1_048_576 if path else 0.0
    except (OSError, ValueError):
        return 0.0


def storage_used_mb(db: Session, ws: int) -> float:
    vids = db.query(func.coalesce(func.sum(Video.size_bytes), 0)).filter(Video.workspace_id == ws).scalar() or 0
    srcs = db.query(func.coalesce(func.sum(ClipProject.size_bytes), 0)).filter(ClipProject.workspace_id == ws).scalar() or 0
    assets = sum(_file_mb(p) for (p,) in db.query(Asset.path).filter(Asset.workspace_id == ws).all())
    return round((vids + srcs) / 1_048_576 + assets, 1)


def _counters() -> dict:
    from ..models import Membership, TikTokAccount
    from . import costs, credits

    def daily_credits(db, ws):
        spent = -float(db.query(func.coalesce(func.sum(CreditEntry.delta), 0.0)).filter(
            CreditEntry.workspace_id == ws, CreditEntry.created_at >= _day_start(),
            CreditEntry.kind.in_(credits.USAGE_KINDS + ("refund",))).scalar() or 0)
        return round(max(0.0, spent), 2)

    return {
        "daily_credits": daily_credits,
        "ai_video_seconds_month": lambda db, ws: costs.ai_video_seconds_used(db, ws),
        "renders_per_month": lambda db, ws: db.query(Job).filter(
            Job.workspace_id == ws, Job.kind.in_(["render_video", "clip_render"]),
            Job.created_at >= _cycle_start(db, ws), Job.status != "failed").count(),
        "clip_projects_per_month": lambda db, ws: db.query(ClipProject).filter(
            ClipProject.workspace_id == ws, ClipProject.created_at >= _cycle_start(db, ws)).count(),
        "publishes_per_day": lambda db, ws: db.query(Publication).filter(
            Publication.workspace_id == ws, Publication.created_at >= _day_start()).count(),
        "storage_mb": storage_used_mb,
        "max_active_jobs": lambda db, ws: db.query(Job).filter(
            Job.workspace_id == ws, Job.status.in_(["queued", "running"])).count(),
        "seats": lambda db, ws: db.query(Membership).filter_by(workspace_id=ws).count(),
        "tiktok_accounts": lambda db, ws: db.query(TikTokAccount).filter(TikTokAccount.workspace_id == ws).count(),
    }


def usage(db: Session, ws: int) -> dict[str, float]:
    """Current use of every metered limit (the same windows the checks use)."""
    return {k: fn(db, ws) for k, fn in _counters().items()}


def usage_one(db: Session, ws: int, limit: str) -> float:
    return _counters()[limit](db, ws)


_QUOTA_MSG = {
    "daily_credits": "You've reached today's credit limit on the {plan} plan ({limit:g} credits a day). It resets at midnight UTC.",
    "renders_per_month": "You've used this month's {limit:g} renders on the {plan} plan.",
    "clip_projects_per_month": "You've added this month's {limit:g} clipping sources on the {plan} plan.",
    "publishes_per_day": "You've scheduled today's {limit:g} TikTok posts on the {plan} plan.",
    "storage_mb": "Your media storage is full ({used:,.0f} of {limit:,.0f} MB on the {plan} plan). Delete old videos or upgrade.",
}


def require_quota(db: Session, ws: int | None, limit: str, add: float = 1) -> None:
    """Raise PlanLimit if adding `add` would pass the plan's limit for this period. No-op outside workspaces."""
    if ws is None:
        return
    plan = _plan(db, ws)
    cap = float(plan_limits(plan)[limit])
    used = float(usage_one(db, ws, limit))
    if used + add > cap + 1e-9:
        msg = _QUOTA_MSG.get(limit, "This would pass the {plan} plan's limit for {label} ({limit:g}).")
        raise PlanLimit(msg.format(plan=plan.name, limit=cap, used=used, label=LIMITS[limit]["label"].lower())
                        + " Upgrade for a higher limit.")


# ---------------------------------------------------------------- request authorisation
def route_feature(method: str, path_template: str) -> str | None:
    for m, p, feature in _ROUTES:
        if m.match(method) and p.search(path_template):
            return feature
    return None


def authorize_request(db: Session, method: str, path_template: str, ws: int, ws_role: str) -> None:
    """Every studio request: read needs content.read; anything else needs content.write and the plan's feature.
    Reading what you already made stays possible after a downgrade; creating new work does not."""
    write = method not in ("GET", "HEAD", "OPTIONS")
    if not workspace_can(ws_role, "content.write" if write else "content.read"):
        raise HTTPException(403, "Viewers can't make changes in this workspace" if write else "No access to this workspace")
    if write:
        feature = route_feature(method, path_template)
        if feature:
            require_feature(db, ws, feature)


def summary(db: Session, user: User, ws: int, ws_role: str) -> dict:
    """What the signed-in person may do, for the UI (the backend enforces the same rules independently)."""
    plan = _plan(db, ws)
    feats = plan_features(plan)
    lim = plan_limits(plan)
    used = usage(db, ws)
    return {
        "role": user.role, "platform_permissions": sorted(ROLE_PERMISSIONS.get(user.role, set())),
        "workspace_role": ws_role, "workspace_permissions": sorted(WORKSPACE_PERMISSIONS.get(ws_role, set())),
        "plan": {"code": plan.code, "name": plan.name},
        "features": {k: {"label": v["label"], "enabled": k in feats} for k, v in FEATURES.items()},
        "limits": {k: {"label": v["label"], "unit": v["unit"], "limit": lim[k], "used": used.get(k),
                       "period": v.get("period")} for k, v in LIMITS.items()},
    }


def catalogue() -> dict:
    return {"roles": {r: sorted(p) for r, p in ROLE_PERMISSIONS.items()}, "platform_permissions": PLATFORM_PERMISSIONS,
            "workspace_roles": {r: sorted(p) for r, p in WORKSPACE_PERMISSIONS.items()},
            "features": FEATURES, "limits": LIMITS, "editable_limits": JSON_LIMITS}
