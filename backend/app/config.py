"""Application configuration loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import AliasChoices, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _env_path(backend: Path) -> Path:
    """Use a single dotenv file regardless of the process working directory."""
    local = backend / ".env"
    return local if local.is_file() else backend.parent / ".env"


class Settings(BaseSettings):
    """Runtime settings for Atlas Crew AI."""

    model_config = SettingsConfigDict(
        env_file=_env_path(Path(__file__).resolve().parents[1]),
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
        hide_input_in_errors=True,
    )

    app_name: str = "Atlas Crew AI"
    app_env: Literal["development", "test", "production"] = Field(
        default="development", validation_alias=AliasChoices("ENV", "APP_ENV")
    )
    log_level: str = "INFO"

    provider_mode: Literal["mock", "live"] = "mock"
    llm_mode: Literal["fake", "gemini"] = "fake"
    default_currency: Literal["INR", "USD", "EUR", "GBP", "JPY"] = "INR"
    max_revisions: int = Field(default=3, ge=1, le=5)

    gemini_api_key: SecretStr = Field(default=SecretStr(""))
    gemini_disabled: bool = False
    gemini_daily_calls: int = Field(default=200, ge=0)
    gemini_user_daily_calls: int = Field(default=48, ge=0)
    gemini_usage_db: Path = Path("gemini-usage.sqlite3")
    llm_fast_model: str = "gemini-3.8-flash"
    llm_manager_model: str = "gemini-3.8-flash"
    llm_timeout_seconds: float = Field(default=60.0, gt=0.0)
    llm_max_retries: int = Field(default=3, ge=0, le=6)
    llm_max_calls_per_run: int = Field(default=24, ge=1)
    llm_max_tokens_per_run: int = Field(default=120_000, ge=1000)
    activity_slack_threshold_minor: int = Field(default=5000, ge=0)

    api_rate_limit_per_minute: int = Field(default=30, ge=1)
    api_ip_limit_per_minute: int = Field(default=60, ge=1)
    api_max_request_bytes: int = Field(default=32768, ge=1)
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
    supabase_jwt_leeway_seconds: int = Field(default=30, ge=0, le=60)

    @model_validator(mode="after")
    def check_origins(self) -> "Settings":
        for origin in self.api_cors_origins:
            url = urlsplit(origin)
            if (
                url.scheme not in {"http", "https"} or not url.hostname
                or url.username is not None or "*" in origin
                or origin != f"{url.scheme}://{url.netloc}"
                or any(c.isspace() for c in origin)
            ):
                raise ValueError("API_CORS_ORIGINS requires exact HTTP(S) origins.")
        return self

    @property
    def show_auth_diagnostics(self) -> bool:
        """Require an explicit development setting before disclosing 401 reasons."""
        return self.app_env == "development" and "app_env" in self.model_fields_set


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
