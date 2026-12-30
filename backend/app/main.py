"""FastAPI application factory and API error handling."""

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse

from app.api.jwt_auth import SupabaseJWTVerifier
from app.api.routes import default_rate_limit_key, router
from app.api.run_manager import GraphFactory, LLMFactory, ProviderFactory, TripRunManager
from app.api.security import SECURITY_HEADERS, SecurityMiddleware
from app.config import Settings, get_settings
from app.repositories.trips import SupabaseTripRepository, TripRepository
from app.schemas.events import AgentEvent


def create_app(
    settings: Settings | None = None,
    *,
    repository: TripRepository | None = None,
    llm_factory: LLMFactory | None = None,
    providers_factory: ProviderFactory | None = None,
    graph_factory: GraphFactory | None = None,
    rate_limit_key_resolver=None,
) -> FastAPI:
    """Create an API app with replaceable adapters for tests and future M6 wiring."""
    cfg = settings or get_settings()
    app = FastAPI(
        title=cfg.app_name,
        version="0.2.0",
        description="Multi-agent AI travel planner with deterministic budget negotiation and SSE events.",
        docs_url=None if cfg.app_env == "production" else "/docs",
        redoc_url=None if cfg.app_env == "production" else "/redoc",
    )
    app.state.settings = cfg
    manager_kwargs = {"repository": repository}
    if llm_factory is not None:
        manager_kwargs["llm_factory"] = llm_factory
    if providers_factory is not None:
        manager_kwargs["providers_factory"] = providers_factory
    if graph_factory is not None:
        manager_kwargs["graph_factory"] = graph_factory
    selected_repository = repository
    if selected_repository is None and cfg.repository == "supabase":
        selected_repository = SupabaseTripRepository(cfg.supabase_url, cfg.supabase_anon_key, "")
        manager_kwargs["repository"] = selected_repository
    app.state.run_manager = TripRunManager(cfg, **manager_kwargs)
    app.state.jwt_verifier = SupabaseJWTVerifier(cfg)
    app.state.rate_limit_key_resolver = rate_limit_key_resolver or default_rate_limit_key

    if cfg.api_cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=cfg.api_cors_origins,
            allow_credentials=True,
            allow_methods=["GET", "POST", "DELETE"],
            allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "Last-Event-ID", "X-LLM-Mode"],
            expose_headers=["Retry-After"],
        )
    app.add_middleware(
        SecurityMiddleware,
        max_request_bytes=cfg.api_max_request_bytes,
        development=cfg.app_env != "production",
        allowed_origins=cfg.api_cors_origins,
    )

    @app.exception_handler(RequestValidationError)
    async def request_validation_handler(
        request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        del request
        details = [
            {
                "loc": ".".join(str(part) for part in error.get("loc", ())),
                "msg": error.get("msg", "Invalid value."),
                "type": error.get("type", "value_error"),
            }
            for error in exc.errors()
        ]
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "validation_error",
                    "message": "Request validation failed.",
                    "details": details,
                }
            },
        )

    @app.exception_handler(HTTPException)
    async def http_error_handler(request: Request, exc: HTTPException) -> JSONResponse:
        del request
        detail = exc.detail if isinstance(exc.detail, dict) else {}
        defaults = {
            400: ("bad_request", "Request could not be processed."),
            404: ("not_found", "Resource not found."),
            429: ("rate_limited", "Request rate limit reached."),
        }
        code, message = defaults.get(exc.status_code, ("request_error", "Request could not be processed."))
        code = str(detail.get("code", code))
        message = str(detail.get("message", message))
        details = []
        if exc.status_code == 401 and cfg.show_auth_diagnostics and "reason" in detail:
            details.append({"reason": detail["reason"]})
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": code, "message": message, "details": details}},
            headers=exc.headers,
        )

    @app.exception_handler(Exception)
    async def internal_error_handler(request: Request, exc: Exception) -> JSONResponse:
        del exc
        headers = SECURITY_HEADERS.copy()
        origin = request.headers.get("origin")
        if origin is not None and origin in cfg.api_cors_origins:
            headers |= {
                "Access-Control-Allow-Origin": origin,
                "Access-Control-Allow-Credentials": "true",
                "Vary": "Origin",
            }
        return JSONResponse(
            status_code=500,
            headers=headers,
            content={
                "error": {
                    "code": "internal_error",
                    "message": "An internal service error occurred.",
                    "details": [],
                }
            },
        )

    app.include_router(router)

    def custom_openapi() -> dict:
        if app.openapi_schema:
            return app.openapi_schema
        schema = get_openapi(title=cfg.app_name, version="0.2.0", routes=app.routes)
        schema.setdefault("components", {}).setdefault("schemas", {})["AgentEvent"] = (
            AgentEvent.model_json_schema()
        )
        stream_media = schema["paths"]["/api/trips/{trip_id}/stream"]["get"]["responses"]["200"]["content"]["text/event-stream"]
        stream_media["x-sse-event-schema"] = {"$ref": "#/components/schemas/AgentEvent"}
        app.openapi_schema = schema
        return schema

    app.openapi = custom_openapi  # type: ignore[method-assign]
    return app


app = create_app()
