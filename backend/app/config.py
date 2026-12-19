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

    supabase_url: str = ""
    supabase_anon_key: str = ""
    supabase_jwt_aud: str = "authenticated"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
