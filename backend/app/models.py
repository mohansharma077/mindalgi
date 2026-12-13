"""Database models for the whole content lifecycle."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


_clock_offset = timedelta(0)  # tests only: simulate months passing (renewals, expiry)


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None) + _clock_offset


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class TenantMixin:
    """Rows that belong to one workspace. Queries are filtered to the session's workspace automatically
    (see tenancy.py) and new rows are stamped with it."""

    workspace_id: Mapped[int | None] = mapped_column(Integer, index=True)


# ---------------------------------------------------------------- config / security
class AppSetting(Base):
    __tablename__ = "app_settings"
    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[dict | list | str | int | float | bool | None] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class Credential(Base, TimestampMixin):
    """An encrypted provider secret (API key, client secret...). Never returned in plaintext."""

    __tablename__ = "credentials"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, index=True)  # e.g. ANTHROPIC_API_KEY
    encrypted_value: Mapped[str] = mapped_column(Text)
    hint: Mapped[str] = mapped_column(String(40), default="")  # masked form, e.g. "sk-••••1234"


class AuditLog(TenantMixin, Base):
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    actor: Mapped[str] = mapped_column(String(50), default="user")
    action: Mapped[str] = mapped_column(String(100), index=True)
    entity: Mapped[str | None] = mapped_column(String(50))
    entity_id: Mapped[str | None] = mapped_column(String(50))
    details: Mapped[dict | None] = mapped_column(JSON)


class Notification(TenantMixin, Base):
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    level: Mapped[str] = mapped_column(String(20), default="info")  # info|warning|error|action
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text, default="")
    link: Mapped[str | None] = mapped_column(String(300))
    read: Mapped[bool] = mapped_column(Boolean, default=False)


class UsageRecord(TenantMixin, Base):
    """Every (attempted) paid or free provider call: what it cost or would have cost."""

    __tablename__ = "usage_records"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    provider: Mapped[str] = mapped_column(String(50))
    model: Mapped[str | None] = mapped_column(String(100))
    operation: Mapped[str] = mapped_column(String(100))
    input_units: Mapped[float] = mapped_column(Float, default=0)
    output_units: Mapped[float] = mapped_column(Float, default=0)
    unit_type: Mapped[str] = mapped_column(String(30), default="tokens")
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    mocked: Mapped[bool] = mapped_column(Boolean, default=False)
    cached: Mapped[bool] = mapped_column(Boolean, default=False)
    success: Mapped[bool] = mapped_column(Boolean, default=True)
    idea_id: Mapped[int | None] = mapped_column(Integer, index=True)
    script_id: Mapped[int | None] = mapped_column(Integer, index=True)
    video_id: Mapped[int | None] = mapped_column(Integer, index=True)
    error: Mapped[str | None] = mapped_column(Text)
    credits_charged: Mapped[float] = mapped_column(Float, default=0.0)


class Job(TenantMixin, Base, TimestampMixin):
    """Durable background job queue (DB-backed; works without Redis)."""

    __tablename__ = "jobs"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(50), index=True)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)  # queued|running|done|failed
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    run_after: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    progress: Mapped[str | None] = mapped_column(String(200))
    last_error: Mapped[str | None] = mapped_column(Text)
    result: Mapped[dict | None] = mapped_column(JSON)
    priority: Mapped[int] = mapped_column(Integer, default=0, index=True)  # from the workspace's plan


# ---------------------------------------------------------------- research & ideas
class ResearchCycle(TenantMixin, Base):
    __tablename__ = "research_cycles"
    id: Mapped[int] = mapped_column(primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    status: Mapped[str] = mapped_column(String(20), default="running")
    sources: Mapped[list | None] = mapped_column(JSON)  # [{source, status, count, note}]
    idea_count: Mapped[int] = mapped_column(Integer, default=0)
    generated_by: Mapped[str] = mapped_column(String(100), default="")
    notes: Mapped[str | None] = mapped_column(Text)


class TrendSignal(TenantMixin, Base):
    __tablename__ = "trend_signals"
    id: Mapped[int] = mapped_column(primary_key=True)
    cycle_id: Mapped[int | None] = mapped_column(ForeignKey("research_cycles.id"), index=True)
    source: Mapped[str] = mapped_column(String(50), index=True)
    title: Mapped[str] = mapped_column(String(300))
    url: Mapped[str | None] = mapped_column(String(500))
    metric_value: Mapped[float | None] = mapped_column(Float)
    metric_label: Mapped[str | None] = mapped_column(String(100))  # e.g. "Wikipedia views (yesterday)"
    is_estimated: Mapped[bool] = mapped_column(Boolean, default=False)
    category: Mapped[str | None] = mapped_column(String(50))
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    raw: Mapped[dict | None] = mapped_column(JSON)


IDEA_STATUSES = [
    "discovered", "researching", "approved", "in_production",
    "ready_to_publish", "published", "performing", "rejected",
]


class Idea(TenantMixin, Base, TimestampMixin):
    __tablename__ = "ideas"
    id: Mapped[int] = mapped_column(primary_key=True)
    cycle_id: Mapped[int | None] = mapped_column(ForeignKey("research_cycles.id"), index=True)
    title: Mapped[str] = mapped_column(String(300))
    concept: Mapped[str] = mapped_column(Text, default="")
    territory: Mapped[str] = mapped_column(String(100), default="")
    target_audience: Mapped[str] = mapped_column(Text, default="")
    hook: Mapped[str] = mapped_column(Text, default="")
    storyline: Mapped[str] = mapped_column(Text, default="")
    emotional_trigger: Mapped[str] = mapped_column(String(200), default="")
    visual_direction: Mapped[str] = mapped_column(Text, default="")
    visual_style: Mapped[str] = mapped_column(String(100), default="")
    est_duration_s: Mapped[int] = mapped_column(Integer, default=45)
    payoff: Mapped[str] = mapped_column(Text, default="")
    comment_opportunity: Mapped[str] = mapped_column(Text, default="")
    share_reason: Mapped[str] = mapped_column(Text, default="")
    originality: Mapped[str] = mapped_column(Text, default="")
    trend_type: Mapped[str] = mapped_column(String(20), default="evergreen")  # evergreen|trending|seasonal
    source_signals: Mapped[list | None] = mapped_column(JSON)
    scores: Mapped[dict] = mapped_column(JSON, default=dict)  # 8 dimensions, 0-10
    score_notes: Mapped[dict | None] = mapped_column(JSON)  # which inputs are estimated
    opportunity_score: Mapped[float] = mapped_column(Float, default=0.0, index=True)
    approaches: Mapped[list | None] = mapped_column(JSON)  # 3 creative approaches
    status: Mapped[str] = mapped_column(String(30), default="discovered", index=True)
    rejection_reason: Mapped[str | None] = mapped_column(Text)
    generated_by: Mapped[str] = mapped_column(String(100), default="")
    fingerprint: Mapped[str] = mapped_column(String(64), index=True, default="")
    parent_idea_id: Mapped[int | None] = mapped_column(Integer)  # follow-up content

    scripts: Mapped[list[Script]] = relationship(back_populates="idea", cascade="all, delete-orphan")


class Script(TenantMixin, Base, TimestampMixin):
    __tablename__ = "scripts"
    id: Mapped[int] = mapped_column(primary_key=True)
    idea_id: Mapped[int] = mapped_column(ForeignKey("ideas.id"), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    title: Mapped[str] = mapped_column(String(300))
    hook: Mapped[str] = mapped_column(Text, default="")
    alt_hooks: Mapped[list] = mapped_column(JSON, default=list)
    voiceover: Mapped[str] = mapped_column(Text, default="")
    scenes: Mapped[list] = mapped_column(JSON, default=list)
    music_direction: Mapped[str] = mapped_column(Text, default="")
    editing_notes: Mapped[str] = mapped_column(Text, default="")
    tiktok_caption: Mapped[str] = mapped_column(Text, default="")
    hashtags: Mapped[list] = mapped_column(JSON, default=list)
    claims: Mapped[list] = mapped_column(JSON, default=list)  # [{claim, confidence, source_hint, needs_verification}]
    duration_s: Mapped[int] = mapped_column(Integer, default=45)
    visual_style: Mapped[str] = mapped_column(String(100), default="")
    voice_style: Mapped[str] = mapped_column(String(100), default="")
    status: Mapped[str] = mapped_column(String(30), default="draft")  # draft|approved|archived
    generated_by: Mapped[str] = mapped_column(String(100), default="")
    storyboard: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # shot-by-shot plan (services/storyboard.py)

    idea: Mapped[Idea] = relationship(back_populates="scripts")


# ---------------------------------------------------------------- media
class Asset(TenantMixin, Base):
    __tablename__ = "assets"
    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    kind: Mapped[str] = mapped_column(String(20), index=True)  # image|video|voice|music|sfx|subtitle
    provider: Mapped[str] = mapped_column(String(50))
    prompt: Mapped[str | None] = mapped_column(Text)
    prompt_hash: Mapped[str | None] = mapped_column(String(64), index=True)  # cache key
    path: Mapped[str] = mapped_column(String(500))
    license: Mapped[str] = mapped_column(String(100), default="unknown")
    license_notes: Mapped[str | None] = mapped_column(Text)
    script_id: Mapped[int | None] = mapped_column(Integer, index=True)
    scene_index: Mapped[int | None] = mapped_column(Integer)
    meta: Mapped[dict | None] = mapped_column(JSON)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    reusable: Mapped[bool] = mapped_column(Boolean, default=True)
    is_placeholder: Mapped[bool] = mapped_column(Boolean, default=False)


class Video(TenantMixin, Base, TimestampMixin):
    __tablename__ = "videos"
    id: Mapped[int] = mapped_column(primary_key=True)
    script_id: Mapped[int | None] = mapped_column(ForeignKey("scripts.id"), index=True, nullable=True)
    idea_id: Mapped[int | None] = mapped_column(Integer, index=True, nullable=True)
    source: Mapped[str] = mapped_column(String(20), default="script")  # script|clip
    clip_id: Mapped[int | None] = mapped_column(Integer, index=True, nullable=True)  # Clipping Studio clip
    variant: Mapped[str] = mapped_column(String(20), default="A")
    edit_style: Mapped[str] = mapped_column(String(50), default="cinematic")
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    # queued|rendering|rendered|failed|approved|rejected
    path: Mapped[str | None] = mapped_column(String(500))
    thumbnail_path: Mapped[str | None] = mapped_column(String(500))
    duration_s: Mapped[float | None] = mapped_column(Float)
    width: Mapped[int] = mapped_column(Integer, default=1080)
    height: Mapped[int] = mapped_column(Integer, default=1920)
    fps: Mapped[int] = mapped_column(Integer, default=30)
    size_bytes: Mapped[int | None] = mapped_column(Integer)
    validation: Mapped[dict | None] = mapped_column(JSON)
    render_log: Mapped[str | None] = mapped_column(Text)
    uses_placeholder_media: Mapped[bool] = mapped_column(Boolean, default=False)
    ai_generated: Mapped[bool] = mapped_column(Boolean, default=True)  # drives AI-content disclosure
    review_notes: Mapped[str | None] = mapped_column(Text)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    video_mode: Mapped[str] = mapped_column(String(20), default="free")  # free|hero|full
    edit_profile: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # shots, pacing, methods (feeds analytics)


# ---------------------------------------------------------------- tiktok / publishing
class TikTokAccount(TenantMixin, Base, TimestampMixin):
    __tablename__ = "tiktok_accounts"
    id: Mapped[int] = mapped_column(primary_key=True)
    open_id: Mapped[str] = mapped_column(String(100), unique=True)
    display_name: Mapped[str | None] = mapped_column(String(200))
    username: Mapped[str | None] = mapped_column(String(200))
    avatar_url: Mapped[str | None] = mapped_column(String(500))
    follower_count: Mapped[int | None] = mapped_column(Integer)
    following_count: Mapped[int | None] = mapped_column(Integer)
    likes_count: Mapped[int | None] = mapped_column(Integer)
    video_count: Mapped[int | None] = mapped_column(Integer)
    scopes: Mapped[str] = mapped_column(String(500), default="")
    access_token_enc: Mapped[str] = mapped_column(Text)
    refresh_token_enc: Mapped[str | None] = mapped_column(Text)
    access_expires_at: Mapped[datetime | None] = mapped_column(DateTime)
    refresh_expires_at: Mapped[datetime | None] = mapped_column(DateTime)
    is_mock: Mapped[bool] = mapped_column(Boolean, default=False)


class OAuthState(TenantMixin, Base):
    __tablename__ = "oauth_states"
    state: Mapped[str] = mapped_column(String(100), primary_key=True)
    code_verifier: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Publication(TenantMixin, Base, TimestampMixin):
    __tablename__ = "publications"
    id: Mapped[int] = mapped_column(primary_key=True)
    video_id: Mapped[int] = mapped_column(ForeignKey("videos.id"), index=True)
    caption: Mapped[str] = mapped_column(Text, default="")
    hashtags: Mapped[list] = mapped_column(JSON, default=list)
    privacy_level: Mapped[str] = mapped_column(String(40), default="SELF_ONLY")
    mode: Mapped[str] = mapped_column(String(20), default="draft")  # direct|draft|manual
    disable_comment: Mapped[bool] = mapped_column(Boolean, default=False)
    disable_duet: Mapped[bool] = mapped_column(Boolean, default=True)
    disable_stitch: Mapped[bool] = mapped_column(Boolean, default=True)
    # TikTok commercial content disclosure: promoting yourself / a third party (paid partnership)
    brand_organic: Mapped[bool] = mapped_column(Boolean, default=False)
    brand_content: Mapped[bool] = mapped_column(Boolean, default=False)
    ai_disclosure: Mapped[bool] = mapped_column(Boolean, default=True)
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    status: Mapped[str] = mapped_column(String(30), default="awaiting_approval", index=True)
    # awaiting_approval|scheduled|publishing|processing|published|sent_to_drafts|manual_pending|failed|cancelled
    approved: Mapped[bool] = mapped_column(Boolean, default=False)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime)
    tiktok_publish_id: Mapped[str | None] = mapped_column(String(100))
    tiktok_video_id: Mapped[str | None] = mapped_column(String(100), index=True)
    share_url: Mapped[str | None] = mapped_column(String(500))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(Text)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime)
    published_at: Mapped[datetime | None] = mapped_column(DateTime)
    content_fingerprint: Mapped[str] = mapped_column(String(64), index=True, default="")


class VideoMetric(TenantMixin, Base):
    __tablename__ = "video_metrics"
    id: Mapped[int] = mapped_column(primary_key=True)
    publication_id: Mapped[int] = mapped_column(ForeignKey("publications.id"), index=True)
    captured_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    views: Mapped[int | None] = mapped_column(Integer)
    likes: Mapped[int | None] = mapped_column(Integer)
    comments: Mapped[int | None] = mapped_column(Integer)
    shares: Mapped[int | None] = mapped_column(Integer)
    saves: Mapped[int | None] = mapped_column(Integer)  # not exposed by Display API -> None unless entered
    avg_watch_time_s: Mapped[float | None] = mapped_column(Float)  # only from TikTok Studio (manual entry)
    completion_rate: Mapped[float | None] = mapped_column(Float)
    retention_curve: Mapped[list | None] = mapped_column(JSON)
    followers_gained: Mapped[int | None] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String(30), default="tiktok_api")  # tiktok_api|manual|mock


class AccountSnapshot(TenantMixin, Base):
    __tablename__ = "account_snapshots"
    id: Mapped[int] = mapped_column(primary_key=True)
    captured_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    follower_count: Mapped[int | None] = mapped_column(Integer)
    likes_count: Mapped[int | None] = mapped_column(Integer)
    video_count: Mapped[int | None] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String(30), default="tiktok_api")


class StrategyLesson(TenantMixin, Base):
    __tablename__ = "strategy_lessons"
    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    category: Mapped[str] = mapped_column(String(50))  # hook|topic|duration|structure|visual|timing|audience
    insight: Mapped[str] = mapped_column(Text)
    evidence: Mapped[dict | None] = mapped_column(JSON)
    confidence: Mapped[str] = mapped_column(String(20), default="low")  # low|medium|high
    sample_size: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    source: Mapped[str] = mapped_column(String(30), default="analytics")  # analytics|ai|manual


class Comment(TenantMixin, Base):
    __tablename__ = "comments"
    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    publication_id: Mapped[int | None] = mapped_column(Integer, index=True)
    author: Mapped[str | None] = mapped_column(String(200))
    text: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(30), default="uncategorized")
    # question|suggestion|praise|criticism|reaction|spam|uncategorized
    is_spam: Mapped[bool] = mapped_column(Boolean, default=False)
    content_idea: Mapped[str | None] = mapped_column(Text)
    suggested_reply: Mapped[str | None] = mapped_column(Text)
    reply_status: Mapped[str] = mapped_column(String(20), default="none")  # none|suggested|approved|posted_manually
    source: Mapped[str] = mapped_column(String(30), default="manual_import")


# ---------------------------------------------------------------- clipping studio
class ClipProject(TenantMixin, Base, TimestampMixin):
    """A long source video (upload or direct link) that is analysed into short clip candidates."""

    __tablename__ = "clip_projects"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(300), default="Untitled source")
    source_type: Mapped[str] = mapped_column(String(20), default="upload")  # upload|url
    source_url: Mapped[str | None] = mapped_column(String(1000))
    source_path: Mapped[str | None] = mapped_column(String(500))
    rights_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    duration_s: Mapped[float | None] = mapped_column(Float)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    fps: Mapped[float | None] = mapped_column(Float)
    has_audio: Mapped[bool] = mapped_column(Boolean, default=True)
    size_bytes: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(30), default="ingesting", index=True)
    # ingesting|ready|analysing|analysed|failed
    progress: Mapped[str | None] = mapped_column(String(200))
    error: Mapped[str | None] = mapped_column(Text)
    settings: Mapped[dict | None] = mapped_column(JSON)  # min_len, max_len, max_clips, use_ai
    transcript: Mapped[dict | None] = mapped_column(JSON)  # {engine, language, words:[{w,s,e,p}], sentences:[...]}
    signals: Mapped[dict | None] = mapped_column(JSON)  # audio energy, scene cuts, motion, face track
    analysis: Mapped[dict | None] = mapped_column(JSON)  # method, notes, keywords, timings
    credits_charged: Mapped[float] = mapped_column(Float, default=0.0)
    thumbnail_path: Mapped[str | None] = mapped_column(String(500))


class Clip(TenantMixin, Base, TimestampMixin):
    """One detected moment (or a user-made variation) and its edit settings / rendered output."""

    __tablename__ = "clips"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("clip_projects.id"), index=True)
    variant_of: Mapped[int | None] = mapped_column(Integer, index=True)
    variant_label: Mapped[str | None] = mapped_column(String(60))
    rank: Mapped[int] = mapped_column(Integer, default=0)
    start_s: Mapped[float] = mapped_column(Float)
    end_s: Mapped[float] = mapped_column(Float)
    score: Mapped[float] = mapped_column(Float, default=0.0)
    score_breakdown: Mapped[dict | None] = mapped_column(JSON)
    reasons: Mapped[list | None] = mapped_column(JSON)
    moment_type: Mapped[str | None] = mapped_column(String(40))  # hook|story|insight|reaction|highlight|qa
    transcript_text: Mapped[str | None] = mapped_column(Text)
    keywords: Mapped[list | None] = mapped_column(JSON)
    hook_text: Mapped[str | None] = mapped_column(String(300))
    title: Mapped[str | None] = mapped_column(String(300))
    description: Mapped[str | None] = mapped_column(Text)
    hashtags: Mapped[list | None] = mapped_column(JSON)
    copy_source: Mapped[str] = mapped_column(String(20), default="rules")  # rules|ai|user
    edit: Mapped[dict | None] = mapped_column(JSON)  # caption style, reframe, silence removal, zoom cuts...
    status: Mapped[str] = mapped_column(String(20), default="candidate", index=True)
    # candidate|rendering|rendered|failed|discarded
    video_id: Mapped[int | None] = mapped_column(Integer, index=True)
    render_info: Mapped[dict | None] = mapped_column(JSON)  # cuts removed, seconds saved, reframe path stats
    error: Mapped[str | None] = mapped_column(Text)


class CreditEntry(Base):
    """Credit ledger, one per workspace. Positive = grant/refund, negative = usage or expiry."""

    __tablename__ = "credit_ledger"
    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int | None] = mapped_column(Integer, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    delta: Mapped[float] = mapped_column(Float)
    # plan_grant|pack|upgrade_grant|admin_grant|legacy|usage kinds (analysis, clip_render, ai_video, llm, ...)|refund|expiry|clawback
    kind: Mapped[str] = mapped_column(String(30))
    description: Mapped[str] = mapped_column(String(300), default="")
    ref_type: Mapped[str | None] = mapped_column(String(30))
    ref_id: Mapped[int | None] = mapped_column(Integer)
    period: Mapped[str | None] = mapped_column(String(7), index=True)
    allocations: Mapped[list | None] = mapped_column(JSON)  # [[lot_id, amount], ...] which lots paid for a charge
    provider_cost_usd: Mapped[float | None] = mapped_column(Float)  # what the provider actually charged us
    user_id: Mapped[int | None] = mapped_column(Integer)


# ---------------------------------------------------------------- accounts, workspaces, billing
class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120), default="")
    password_hash: Mapped[str] = mapped_column(String(300))
    # Platform role: who the person is (see services/permissions.py). Never settable through public endpoints.
    role: Mapped[str] = mapped_column(String(20), default="USER", index=True)
    _legacy_is_admin: Mapped[bool] = mapped_column("is_admin", Boolean, default=False)  # kept in step with role
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime)
    active_workspace_id: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime)
    failed_logins: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime)
    # Set when the person proves they own the address (verification link, password reset link) or an admin
    # vouches for it. Unverified accounts can't sign in or use the studio.
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime)

    @property
    def email_verified(self) -> bool:
        return self.email_verified_at is not None

    @property
    def is_admin(self) -> bool:
        return self.role == "ADMIN"

    def set_role(self, role: str) -> None:
        if role not in ("ADMIN", "USER"):
            raise ValueError("role must be ADMIN or USER")
        self.role = role
        self._legacy_is_admin = role == "ADMIN"


class AuthToken(Base):
    """One-time link token (email verification, password reset). Only its SHA-256 is stored; single use,
    time-limited."""

    __tablename__ = "auth_tokens"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), index=True)
    purpose: Mapped[str] = mapped_column(String(20), index=True)  # verify_email | reset_password
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    email: Mapped[str] = mapped_column(String(254))  # the address it was sent to (must still match)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    used_at: Mapped[datetime | None] = mapped_column(DateTime)
    ip: Mapped[str | None] = mapped_column(String(64))


class AuthSession(Base):
    """A signed-in browser. Only a SHA-256 of the cookie token is stored."""

    __tablename__ = "auth_sessions"
    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    ip: Mapped[str | None] = mapped_column(String(64))
    user_agent: Mapped[str | None] = mapped_column(String(300))


class Workspace(Base):
    """The billing account: owns the subscription, the credit wallet and all studio content."""

    __tablename__ = "workspaces"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    owner_id: Mapped[int] = mapped_column(Integer, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)  # admin can suspend


ROLES = ["owner", "admin", "editor", "viewer"]


class Membership(Base):
    __tablename__ = "memberships"
    __table_args__ = (UniqueConstraint("workspace_id", "user_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    role: Mapped[str] = mapped_column(String(20), default="editor")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Invite(Base):
    __tablename__ = "invites"
    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id"), index=True)
    email: Mapped[str] = mapped_column(String(254))
    role: Mapped[str] = mapped_column(String(20), default="editor")
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_by: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)


class Plan(Base):
    """A subscription plan. Every plan includes every tool; plans differ in credits and limits."""

    __tablename__ = "plans"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(60))
    tagline: Mapped[str] = mapped_column(String(200), default="")
    sort: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    highlight: Mapped[bool] = mapped_column(Boolean, default=False)
    price_month_pence: Mapped[int] = mapped_column(Integer, default=0)  # VAT-inclusive, GBP
    price_year_pence: Mapped[int] = mapped_column(Integer, default=0)
    monthly_credits: Mapped[int] = mapped_column(Integer, default=0)
    seats: Mapped[int] = mapped_column(Integer, default=1)
    tiktok_accounts: Mapped[int] = mapped_column(Integer, default=1)
    priority: Mapped[int] = mapped_column(Integer, default=0)
    premium_models: Mapped[bool] = mapped_column(Boolean, default=False)
    ai_video_seconds_month: Mapped[int] = mapped_column(Integer, default=0)
    max_clip_source_minutes: Mapped[int] = mapped_column(Integer, default=30)
    max_active_jobs: Mapped[int] = mapped_column(Integer, default=1)
    features: Mapped[list | None] = mapped_column(JSON)  # marketing bullet points shown on the pricing page
    # Enforced by services/permissions.py: feature keys this plan unlocks, and extra numeric limits
    # (daily credits, renders, clip projects, publishes, storage). NULL = the catalogue defaults for the plan code.
    entitlements: Mapped[list | None] = mapped_column(JSON)
    limits: Mapped[dict | None] = mapped_column(JSON)
    stripe_product_id: Mapped[str | None] = mapped_column(String(100))
    stripe_price_month_id: Mapped[str | None] = mapped_column(String(100))
    stripe_price_year_id: Mapped[str | None] = mapped_column(String(100))
    synced_month_pence: Mapped[int | None] = mapped_column(Integer)  # price the Stripe Price was created with
    synced_year_pence: Mapped[int | None] = mapped_column(Integer)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class CreditPack(Base):
    __tablename__ = "credit_packs"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(60))
    credits: Mapped[int] = mapped_column(Integer)
    price_pence: Mapped[int] = mapped_column(Integer)
    validity_days: Mapped[int] = mapped_column(Integer, default=365)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    sort: Mapped[int] = mapped_column(Integer, default=0)
    stripe_product_id: Mapped[str | None] = mapped_column(String(100))
    stripe_price_id: Mapped[str | None] = mapped_column(String(100))
    synced_pence: Mapped[int | None] = mapped_column(Integer)


class Subscription(Base):
    """A workspace's plan. Stripe is the source of truth; this row mirrors it from verified webhooks."""

    __tablename__ = "subscriptions"
    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = mapped_column(Integer, unique=True, index=True)
    plan_code: Mapped[str] = mapped_column(String(40), default="free")
    interval: Mapped[str] = mapped_column(String(10), default="month")  # month|year
    # free|incomplete|trialing|active|past_due|unpaid|canceled
    status: Mapped[str] = mapped_column(String(20), default="free")
    stripe_customer_id: Mapped[str | None] = mapped_column(String(100), index=True)
    stripe_subscription_id: Mapped[str | None] = mapped_column(String(100), index=True)
    stripe_price_id: Mapped[str | None] = mapped_column(String(100))
    stripe_schedule_id: Mapped[str | None] = mapped_column(String(100))
    current_period_start: Mapped[datetime | None] = mapped_column(DateTime)
    current_period_end: Mapped[datetime | None] = mapped_column(DateTime)
    cancel_at_period_end: Mapped[bool] = mapped_column(Boolean, default=False)
    canceled_at: Mapped[datetime | None] = mapped_column(DateTime)
    pending_plan_code: Mapped[str | None] = mapped_column(String(40))  # scheduled downgrade / interval change
    pending_interval: Mapped[str | None] = mapped_column(String(10))
    credit_cycle_start: Mapped[datetime | None] = mapped_column(DateTime)
    credit_cycle_end: Mapped[datetime | None] = mapped_column(DateTime)
    payment_failed_at: Mapped[datetime | None] = mapped_column(DateTime)
    grace_until: Mapped[datetime | None] = mapped_column(DateTime)
    last_event_at: Mapped[datetime | None] = mapped_column(DateTime)  # created time of the last applied Stripe event
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class CreditLot(Base):
    """A batch of credits with its own expiry. Charges use the lot that expires first."""

    __tablename__ = "credit_lots"
    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int | None] = mapped_column(Integer, index=True)
    source: Mapped[str] = mapped_column(String(20))  # plan|upgrade|pack|admin|legacy
    description: Mapped[str] = mapped_column(String(300), default="")
    amount: Mapped[float] = mapped_column(Float)
    remaining: Mapped[float] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    expired: Mapped[bool] = mapped_column(Boolean, default=False)
    grant_key: Mapped[str | None] = mapped_column(String(160), unique=True)  # idempotency for grants
    ref_type: Mapped[str | None] = mapped_column(String(30))
    ref_id: Mapped[str | None] = mapped_column(String(100))


class Payment(Base):
    __tablename__ = "payments"
    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int | None] = mapped_column(Integer, index=True)
    kind: Mapped[str] = mapped_column(String(20))  # subscription|pack
    stripe_id: Mapped[str] = mapped_column(String(100), unique=True)  # invoice id or checkout session id
    payment_intent: Mapped[str | None] = mapped_column(String(100), index=True)
    amount_pence: Mapped[int] = mapped_column(Integer, default=0)
    refunded_pence: Mapped[int] = mapped_column(Integer, default=0)
    currency: Mapped[str] = mapped_column(String(3), default="gbp")
    status: Mapped[str] = mapped_column(String(20))  # paid|failed|refunded|partially_refunded
    description: Mapped[str] = mapped_column(String(300), default="")
    plan_code: Mapped[str | None] = mapped_column(String(40))
    pack_code: Mapped[str | None] = mapped_column(String(40))
    credits: Mapped[float | None] = mapped_column(Float)
    billing_reason: Mapped[str | None] = mapped_column(String(40))
    invoice_url: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class StripeEvent(Base):
    """Every verified webhook event, so each is applied exactly once."""

    __tablename__ = "stripe_events"
    id: Mapped[str] = mapped_column(String(100), primary_key=True)
    type: Mapped[str] = mapped_column(String(80))
    created: Mapped[datetime | None] = mapped_column(DateTime)
    received_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    status: Mapped[str] = mapped_column(String(20), default="processed")  # processed|ignored|failed
    workspace_id: Mapped[int | None] = mapped_column(Integer)
    error: Mapped[str | None] = mapped_column(Text)


class WorkspaceSetting(TenantMixin, Base):
    """Per-workspace preferences (brand, publishing, render...). Platform settings stay in app_settings."""

    __tablename__ = "workspace_settings"
    __table_args__ = (UniqueConstraint("workspace_id", "key"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(100))
    value: Mapped[dict | list | str | int | float | bool | None] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
