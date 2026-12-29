from functools import lru_cache
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration, read from environment variables prefixed RVCC_."""

    model_config = SettingsConfigDict(env_prefix="RVCC_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+asyncpg://rvcc:rvcc@localhost:5432/rvcc"
    # Session lifetime in days. Family devices stay signed in for a long time.
    session_ttl_days: int = 30
    # "auto": mark the session cookie Secure whenever the browser used HTTPS
    # (also behind a reverse proxy that sends X-Forwarded-Proto). true/false force it.
    cookie_secure: Literal["auto"] | bool = "auto"
    # Demo mode runs the simulators (fake readings) and allows demo data. Off in production;
    # the test suite and local development turn it on.
    demo_mode: bool = False
    # How often the event dispatcher checks the outbox when not woken explicitly.
    outbox_poll_seconds: float = 2.0
    log_level: str = "INFO"
    # Atlas, the optional offline voice for announcements (docs/ATLAS.md). Off unless turned on here.
    atlas_enabled: bool = False
    atlas_api_url: str = "http://atlas-renderer:8766"  # used by this server only
    atlas_media_url: str = "http://10.100.0.11:8098"  # where the speakers fetch the clips
    atlas_token_file: str = "/run/secrets/atlas_token"
    atlas_timeout_seconds: float = 15.0
    # Where this server fetches a clip to play it in a browser. Empty = the media address above.
    atlas_clip_url: str = ""
    # Atlas's ears: the local speech recognition service. Used once its token file exists.
    atlas_stt_url: str = "http://atlas-stt:8767"
    atlas_stt_token_file: str = "/run/secrets/atlas_stt_token"
    # Optional OpenAI key for generating Atlas's announcement templates (docs/ATLAS.md). A key in this file is used
    # before one entered in the app.
    openai_api_key_file: str = "/run/secrets/openai_api_key"

    # A typing mistake in an optional voice must not keep the RV's server from starting.
    @field_validator("atlas_enabled", mode="before")
    @classmethod
    def _atlas_on(cls, v: object) -> bool:
        return v is True or str(v).strip().lower() in ("1", "true", "yes", "on")

    @field_validator("atlas_timeout_seconds", mode="before")
    @classmethod
    def _atlas_timeout(cls, v: object) -> float:
        try:
            f = float(str(v))
        except ValueError:
            return 15.0
        return min(max(f, 1.0), 25.0) if f == f else 15.0


@lru_cache
def get_settings() -> Settings:
    return Settings()
