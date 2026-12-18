"""Typed, persisted application preferences with safe defaults."""
from __future__ import annotations

import copy
from typing import Any

from sqlalchemy.orm import Session

from .. import tenancy
from ..models import AppSetting, WorkspaceSetting
from ..security import audit

DEFAULTS: dict[str, Any] = {
    "budget": {
        "monthly_limit_usd": 30.0,
        "daily_limit_usd": 3.0,
        "per_video_limit_usd": 1.50,
        "require_confirmation_above_usd": 0.25,  # single-call estimates above this need an explicit confirm
        "allow_paid_calls": True,
    },
    "models": {
        "premium": "claude-opus-5-5",   # ideas, scripts, strategy (high-value creative)
        "cheap": "claude-haiku-5-5",    # classification, comment triage, small rewrites
        "premium_effort": "high",
        "ai_enabled": True,             # False = keep the key but use offline generators (no API calls)
    },
    "media_providers": {
        "image": "auto",   # auto|openai|replicate|fal|local
        "video": "auto",   # auto|runway|fal|replicate|local (image motion + motion graphics only)
        "voice": "auto",   # auto|elevenlabs|openai|local
    },
    "publishing": {
        "videos_per_day_target": 1,
        "max_videos_per_day": 2,
        "require_approval": True,          # every publication must be approved by you
        "auto_publish_enabled": False,     # only takes effect if you explicitly enable it
        "auto_publish_acknowledged_at": None,
        "default_privacy": "SELF_ONLY",    # unaudited TikTok apps can only post SELF_ONLY
        "default_mode": "draft",           # draft (inbox) | direct | manual
        "ai_disclosure_default": True,
        "timezone": "UTC",
        "fallback_posting_hours": [12, 19],  # used only until real account data exists
        "media_transfer": "pull",          # TikTok pulls the video from a signed link (falls back to file upload)
    },
    # ---- platform settings (admin only; shared by every workspace)
    "tiktok_platform": {
        # Set by an admin once TikTok approves the app's audit. TikTok doesn't report it through the API, and its
        # privacy options are no guide (unaudited apps can be offered all three and still be refused).
        "app_reviewed": False,
    },
    "clipping_platform": {
        "sources": {"upload": True, "direct_url": True, "hls": True},  # import sources switched on for everyone
        "live_max_concurrent": 2,     # live recordings running at once across the platform
        "live_segment_s": 60,         # recorded and scanned for highlights one segment at a time
    },
    "billing": {
        "currency": "gbp",
        "credits_per_usd": 250,            # credits charged per $1 of provider list cost (sets the margin)
        "gbp_per_usd": 0.79,               # for margin reports only
        "vat_rate": 0.20,                  # plan and pack prices are VAT-inclusive
        "card_fee_pct": 0.025,             # Stripe fee assumption for margin reports (UK cards are lower)
        "card_fee_fixed_pence": 20,
        "min_gross_margin": 0.40,          # admin pricing check warns below this worst-case margin
        "grace_days": 7,                   # keep plan features this long after a failed renewal payment
        "analysis_per_source_minute": 1.0, # clipping analysis (local transcription + vision)
        "render_per_output_minute": 2.0,   # clip and video renders (local FFmpeg)
        "min_render_charge": 1.0,
        "local_compute_usd_per_minute": 0.002,  # our server cost estimate for one minute of local processing
        "portal_configuration_id": None,
        "stripe_ids_mode": None,           # "test" or "live": which Stripe account mode the saved ids belong to
        "public_signup": True,
    },
    "platform_budget": {"daily_limit_usd": 50.0, "monthly_limit_usd": 800.0, "allow_paid_calls": True},
    "clipping": {"min_len": 20, "max_len": 60, "max_clips": 8, "min_score": 45, "whisper_model": "base.en",
                 "max_source_minutes": 180, "max_upload_mb": 4096},
    "clipping_brand": {"logo_path": None},  # the workspace logo for clip overlays
    "render": {"fps": 30, "crf": 21, "preset": "medium", "default_style": "cinematic", "music_volume": 0.12},
    "research": {"ideas_per_cycle": 30, "territories": [
        "human psychology", "mind-blowing facts", "philosophical questions", "mysterious stories",
        "science & technology", "AI discoveries", "human behaviour", "unexplained phenomena",
        "surreal visual storytelling", "interactive puzzles & challenges"], "region": "US"},
    "brand": {
        "name": "Mindalgi",
        "handle_idea": "@the.quiet.anomaly",
        "positioning": "Cinematic micro-documentaries about the strange machinery of the mind and the universe — every video opens on an impossible image and ends on a question you can't stop thinking about.",
        "voice": "Calm, intimate, precise narrator. Never shouts. Lets silence do work.",
        "visual_language": {
            "palette": ["#07070B", "#1B1B2F", "#7C5CFF", "#00E0C6", "#F5F1E8"],
            "look": "Deep blacks, a single motivated light source, volumetric haze, teal/violet accents, film grain, slow push-ins.",
            "typography": "Bold condensed sans for hooks; thin serif italic for the closing question.",
            "signature": "Every video opens on a 'wrong' image (an impossible detail) and closes with a white-on-black question card.",
        },
        "pillars": ["The Mind Is Lying To You", "Impossible But True", "Questions With No Floor", "Watch Again"],
    },
}


# Shared by the whole platform and editable only by admins. Everything else is per workspace.
PLATFORM_KEYS = {"models", "media_providers", "billing", "platform_budget", "clipping_platform", "tiktok_platform"}


def _merge(base: Any, value: Any) -> Any:
    if isinstance(base, dict) and isinstance(value, dict):
        base.update(value)
        return base
    return value


def get_setting(db: Session, key: str) -> Any:
    value = copy.deepcopy(DEFAULTS.get(key))
    row = db.get(AppSetting, key)  # platform value (or the pre-SaaS single-user value as a default)
    if row is not None:
        value = _merge(value, row.value)
    ws = tenancy.current(db)
    if ws is not None and key not in PLATFORM_KEYS:
        wrow = db.query(WorkspaceSetting).filter_by(key=key).one_or_none()
        if wrow is not None:
            value = _merge(value, copy.deepcopy(wrow.value))
    return value


def all_settings(db: Session) -> dict[str, Any]:
    return {k: get_setting(db, k) for k in DEFAULTS}


def update_setting(db: Session, key: str, value: Any) -> Any:
    if key not in DEFAULTS:
        raise KeyError(key)
    current = get_setting(db, key)
    if isinstance(current, dict) and isinstance(value, dict):
        current.update(value)
        value = current
    ws = tenancy.current(db)
    if ws is not None and key not in PLATFORM_KEYS:
        row = db.query(WorkspaceSetting).filter_by(key=key).one_or_none()
        if row:
            row.value = value
        else:
            db.add(WorkspaceSetting(key=key, value=value))
    else:
        row = db.get(AppSetting, key)
        if row:
            row.value = value
        else:
            db.add(AppSetting(key=key, value=value))
    audit(db, "settings.update", "setting", key, {"keys": list(value.keys()) if isinstance(value, dict) else None})
    db.commit()
    return value
