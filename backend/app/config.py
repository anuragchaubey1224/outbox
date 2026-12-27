"""Central configuration. Everything tunable lives here, nothing is hardcoded downstream."""

from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = BACKEND_ROOT / "data"
RESUME_DIR = DATA_DIR / "resumes"
PROFILE_PATH = DATA_DIR / "profile.json"

Effort = Literal["low", "medium", "high", "xhigh", "max"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=[BACKEND_ROOT.parent / ".env", BACKEND_ROOT / ".env"],
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- Claude -------------------------------------------------------
    anthropic_api_key: str | None = None
    apply_model: str = "claude-opus-5-6"

    # Opus 5.6 defaults to `medium` effort, so we set it explicitly per step.
    # Extraction is mostly transcription -> medium is plenty.
    # Drafting is judgement-heavy -> high earns its cost.
    apply_effort_extract: Effort = "medium"
    apply_effort_draft: Effort = "high"
    apply_effort_verify: Effort = "medium"

    # Opus 5.6 safety classifiers can return stop_reason="refusal". Server-side
    # fallback re-runs the request on another model inside the same call.
    enable_refusal_fallback: bool = True

    # --- Safety rails -------------------------------------------------
    max_sends_per_day: int = 25
    require_confirm_new_recipient: bool = True

    # Minimum extraction confidence below which we never auto-proceed.
    min_extraction_confidence: float = 0.7

    # --- Mail (Phase 2) -----------------------------------------------
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    imap_host: str = "imap.gmail.com"
    imap_port: int = 993
    mail_address: str | None = None
    mail_app_password: str | None = None
    encryption_key: str | None = None

    # --- Storage ------------------------------------------------------
    # SQLite by default: no server to run. The SQLAlchemy models are
    # Postgres-compatible, so Phase 6 only changes this URL.
    database_url: str = f"sqlite:///{DATA_DIR / 'outbox.db'}"

    # Refuse to apply to the same company+role twice within this window.
    dedupe_window_days: int = 90

    # --- Background work -----------------------------------------------
    # 0 disables the in-process reply poller; use an external scheduler then.
    reply_poll_minutes: int = 15

    # --- API ----------------------------------------------------------
    # Shared secret for the dashboard API. No default: an unset key makes the
    # API refuse everything, which is the right failure for a deployed service.
    api_key: str | None = None
    cors_origins: str = "http://localhost:3000"

    # --- Infra ----------------------------------------------------------
    telegram_bot_token: str | None = None
    # Telegram signs every webhook delivery with this. Without it, anyone who learns
    # the URL can post fake updates to the bot.
    telegram_webhook_secret: str | None = None
    # Public HTTPS base for the webhook, e.g. https://outbox.up.railway.app
    public_base_url: str | None = None


settings = Settings()
