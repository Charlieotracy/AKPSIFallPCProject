"""Application settings, read from environment variables and an optional `.env` file.

Fail-closed rules (design doc, "Identity and settings"):
- A missing APP_ENV means "prod".
- The dev identity may only be enabled when APP_ENV is "local" or "test".
- "prod" has no default database; DATABASE_URL must be set.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

LOCAL_SQLITE_URL = "sqlite+aiosqlite:///./jev_uw_local.db"


class Settings(BaseSettings):
    # `.env` is resolved from the working directory (backend/ for every documented command).
    # extra="ignore" lets .env hold keys meant for other components.
    # hide_input_in_errors: a validation error must never echo DATABASE_URL (it holds a password).
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", hide_input_in_errors=True
    )

    app_env: Literal["local", "test", "prod"] = "prod"
    dev_identity_enabled: bool = False
    database_url: str | None = None
    # POST /chat. Unset ANTHROPIC_API_KEY: extraction uses offline rules. No Jev key: every Jev
    # decision uses the offline rule-based decider (app/agent/offline.py).
    anthropic_api_key: SecretStr | None = None
    openrouter_api_key: SecretStr | None = None
    openrouter_jev_model: str = "typesafe/jev-1.14"
    jev_api_key: SecretStr | None = None
    jev_api_base_url: str | None = None

    # Seat watcher (in-process background loop). Off in tests; they call check_due_watches().
    watcher_enabled: bool = True
    watch_poll_seconds: int = Field(60, ge=15, le=3600)
    # Confirm tokens (POST /tasks/{id}/confirm) are single-use and expire after this long.
    confirm_token_ttl_seconds: int = Field(300, ge=30, le=3600)
    # Repo-level fixtures/ (course catalog, saved PrairieTest pages). Unset: <repo>/fixtures.
    fixtures_dir: str | None = None
    # "fixture": the synthetic catalog. "browser": the extension fetches UW's public course
    # API in the user's browser and posts packages back (app/courses/live.py). The backend
    # itself never calls UW.
    course_source: Literal["fixture", "browser"] = "fixture"

    @property
    def fixture_routes_enabled(self) -> bool:
        """Saved fixture pages and the /dev seat controls exist only outside prod."""
        return self.app_env in ("local", "test")

    @property
    def jev_credentials_configured(self) -> bool:
        """True when chat should call the configured Jev decider instead of offline rules."""
        return bool(self.openrouter_api_key or self.jev_api_key)

    @field_validator("database_url", "jev_api_base_url", "fixtures_dir")
    @classmethod
    def _empty_url_is_unset(cls, value: str | None) -> str | None:
        return value or None

    @field_validator("anthropic_api_key", "jev_api_key", "openrouter_api_key", mode="before")
    @classmethod
    def _empty_key_is_unset(cls, value: object) -> object:
        return value or None

    @model_validator(mode="after")
    def _dev_identity_only_outside_prod(self) -> Settings:
        if self.dev_identity_enabled and self.app_env == "prod":
            raise ValueError("DEV_IDENTITY_ENABLED is only allowed when APP_ENV is local or test")
        return self

    @property
    def resolved_database_url(self) -> str:
        if self.database_url:
            return self.database_url
        if self.app_env in ("local", "test"):
            return LOCAL_SQLITE_URL
        raise ValueError("DATABASE_URL is required when APP_ENV is prod")
