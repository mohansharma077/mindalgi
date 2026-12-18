"""Series tables. Workspace-owned (TenantMixin) like every studio table."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from ...db import Base
from ...models import TenantMixin, TimestampMixin


class Series(TenantMixin, Base, TimestampMixin):
    __tablename__ = "series"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    niche: Mapped[str] = mapped_column(String(40))              # catalog.NICHES key, or "custom"
    niche_custom: Mapped[str] = mapped_column(Text, default="")  # the creator's own topic description
    art_style: Mapped[str] = mapped_column(String(40))
    caption_style: Mapped[str] = mapped_column(String(40))
    voice_style: Mapped[str] = mapped_column(String(40))
    music_moods: Mapped[list] = mapped_column(JSON, default=list)      # generated beds, one picked per episode
    music_asset_ids: Mapped[list] = mapped_column(JSON, default=list)  # the creator's own licensed tracks
    glitch: Mapped[bool] = mapped_column(Boolean, default=False)
    motion_hook: Mapped[bool] = mapped_column(Boolean, default=False)  # AI video for the first scene (Pro)
    length: Mapped[str] = mapped_column(String(10), default="short")   # short (30-40 s) | long (60-70 s)
    post_time: Mapped[str] = mapped_column(String(5), default="18:00")  # HH:MM in `timezone`
    timezone: Mapped[str] = mapped_column(String(60), default="Europe/London")
    days: Mapped[list] = mapped_column(JSON, default=lambda: [0, 1, 2, 3, 4, 5, 6])  # Monday = 0
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime, index=True)  # UTC, when to start the next episode
    episodes: Mapped[list] = mapped_column(JSON, default=list)
    # [{title, idea_id, script_id, video_id, planned_for, status, error, at}]
    last_error: Mapped[str | None] = mapped_column(Text)
    episode_count: Mapped[int] = mapped_column(Integer, default=0)
