"""AI Video Clipper tables. Workspace-owned (TenantMixin) like every studio table."""
from __future__ import annotations

from sqlalchemy import JSON, Boolean, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from ...db import Base
from ...models import TenantMixin, TimestampMixin


# ---------------------------------------------------------------- clipping studio
class ClipProject(TenantMixin, Base, TimestampMixin):
    """A long source video (upload or direct link) that is analysed into short clip candidates."""

    __tablename__ = "clip_projects"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(300), default="Untitled source")
    source_type: Mapped[str] = mapped_column(String(20), default="upload")  # upload|url|live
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
    # recording|ingesting|ready|analysing|analysed|failed
    progress: Mapped[str | None] = mapped_column(String(200))
    error: Mapped[str | None] = mapped_column(Text)
    settings: Mapped[dict | None] = mapped_column(JSON)  # min_len, max_len, max_clips, use_ai
    transcript: Mapped[dict | None] = mapped_column(JSON)  # {engine, language, words:[{w,s,e,p}], sentences:[...]}
    signals: Mapped[dict | None] = mapped_column(JSON)  # audio energy, scene cuts, motion, face track
    analysis: Mapped[dict | None] = mapped_column(JSON)  # method, notes, keywords, timings
    credits_charged: Mapped[float] = mapped_column(Float, default=0.0)
    live: Mapped[dict | None] = mapped_column(JSON)  # live recording: url, segments, markers, state
    thumbnail_path: Mapped[str | None] = mapped_column(String(500))
    # Browser-playable copy for sources browsers can't play (e.g. Ogg Theora): None = not needed,
    # "pending" / "failed", or the media path of the MP4 preview. Analysis and renders always use the original.
    preview: Mapped[str | None] = mapped_column(String(500))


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
