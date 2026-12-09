"""FastAPI application factory."""

from fastapi import FastAPI

from app.config import Settings, get_settings


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application."""
    cfg = settings or get_settings()
    app = FastAPI(
        title=cfg.app_name,
        version="0.1.0",
        description="Multi-agent AI travel planner with deterministic budget negotiation.",
    )

    @app.get("/health")
    def healthcheck() -> dict[str, str]:
        return {
            "status": "ok",
            "env": cfg.app_env,
            "provider_mode": cfg.provider_mode,
            "llm_mode": cfg.llm_mode,
        }

    return app


app = create_app()
