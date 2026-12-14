"""Application configuration, loaded from environment variables / backend/.env."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BACKEND_DIR / "data"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=str(BACKEND_DIR / ".env"), extra="ignore")

    app_name: str = "Mindalgi"
    environment: str = "development"

    # Database: SQLite by default (zero setup). Set to postgresql+psycopg://... for Postgres.
    database_url: str = f"sqlite:///{(DATA_DIR / 'viralmind.db').as_posix()}"

    # Master key used to encrypt stored provider secrets / OAuth tokens (Fernet, urlsafe base64, 32 bytes).
    # If unset, one is generated on first run into backend/data/.master_key.
    mindalgi_master_key: str | None = None
    viralmind_master_key: str | None = None  # old name (before the rename to Mindalgi), still honoured

    # Optional bearer token protecting the API (recommended if you expose beyond localhost).
    app_access_token: str | None = None

    frontend_origin: str = "http://localhost:3000"
    public_backend_url: str = "http://localhost:8000"

    # Media
    media_dir: Path = DATA_DIR / "media"
    ffmpeg_path: str | None = None  # auto-detected (system ffmpeg, else imageio-ffmpeg bundle)

    # Background worker
    worker_enabled: bool = True
    worker_interval_seconds: int = 15

    # Rate limiting (requests per minute per client IP)
    rate_limit_per_minute: int = 240
    # Extra per-email / per-IP limits on sign-in, sign-up, verification and password reset (services/ratelimit.py)
    auth_rate_limits: bool = True
    # Lifetimes of emailed one-time links
    verify_token_hours: int = 24
    reset_token_minutes: int = 60


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    s.media_dir.mkdir(parents=True, exist_ok=True)
    return s
