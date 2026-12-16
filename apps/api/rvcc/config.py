from functools import lru_cache
from typing import Literal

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


@lru_cache
def get_settings() -> Settings:
    return Settings()
