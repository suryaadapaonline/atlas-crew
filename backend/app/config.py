"""Application configuration loaded from environment variables."""

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for Atlas Crew AI."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Atlas Crew AI"
    app_env: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"

    provider_mode: Literal["mock", "live"] = "mock"
    llm_mode: Literal["fake", "gemini"] = "fake"
    default_currency: Literal["INR", "USD", "EUR", "GBP", "JPY"] = "INR"
    max_revisions: int = Field(default=3, ge=1, le=5)

    gemini_api_key: SecretStr = Field(default=SecretStr(""))
    llm_fast_model: str = "gemini-3.8-flash"
    llm_manager_model: str = "gemini-3.8-flash"
    llm_timeout_seconds: float = Field(default=60.0, gt=0.0)
    llm_max_retries: int = Field(default=3, ge=0, le=6)
    llm_max_calls_per_run: int = Field(default=24, ge=1)
    llm_max_tokens_per_run: int = Field(default=120_000, ge=1000)
    activity_slack_threshold_minor: int = Field(default=5000, ge=0)

    api_rate_limit_per_minute: int = Field(default=30, ge=1)
    api_rate_limit_window_seconds: int = Field(default=60, ge=1)
    api_max_concurrent_runs: int = Field(default=4, ge=1)
    api_sse_heartbeat_seconds: float = Field(default=15.0, gt=0.0)
    api_run_ttl_seconds: int = Field(default=3600, ge=1)
    api_max_stored_runs: int = Field(default=1000, ge=1)
    api_trusted_proxy_count: int = Field(default=0, ge=0)
    api_cors_origins: list[str] = Field(default_factory=list)

    supabase_url: str = ""
    supabase_anon_key: str = ""
    repository: Literal["memory", "supabase"] = "memory"
    supabase_jwt_mode: Literal["jwks", "hs256"] = "jwks"
    supabase_jwt_secret: SecretStr = Field(default=SecretStr(""))
    supabase_jwt_aud: str = "authenticated"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
