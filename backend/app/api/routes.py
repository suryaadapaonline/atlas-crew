"""Milestone 4 trip and event-stream endpoints."""

import asyncio
import json
from collections.abc import AsyncIterator
from ipaddress import ip_address
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse

from app.api.dependencies import CurrentUser, get_current_user
from app.api.run_manager import RunLimitError, TripRunManager
from app.api.schemas import (
    ApiErrorResponse,
    CreateTripResponse,
    HealthResponse,
    TripListItem,
    TripListResponse,
    TripStatusResponse,
)
from app.schemas.trip_request import TripRequest


def default_rate_limit_key(request: Request, trusted_proxy_count: int) -> str:
    """Resolve the client address, trusting only the configured rightmost proxies."""
    peer = request.client.host if request.client else "unknown"
    if trusted_proxy_count <= 0:
        return peer
    addresses = [
        part.strip()
        for value in request.headers.getlist("x-forwarded-for")
        for part in value.split(",")
    ]
    if len(addresses) < trusted_proxy_count:
        return peer
    try:
        return str(ip_address(addresses[-trusted_proxy_count]))
    except ValueError:
        return peer

router = APIRouter()


@router.get("/health", response_model=HealthResponse, tags=["system"])
async def healthcheck(request: Request) -> HealthResponse:
    """Report service readiness and selected runtime modes."""
    settings = request.app.state.settings
    return HealthResponse(
        status="ok",
        env=settings.app_env,
        provider_mode=settings.provider_mode,
        llm_mode="fake" if settings.gemini_disabled else settings.llm_mode,
    )


@router.post(
    "/api/trips",
    response_model=CreateTripResponse,
    status_code=202,
    tags=["trips"],
    responses={
        403: {"model": ApiErrorResponse, "description": "Requested AI mode is unavailable."},
        413: {"model": ApiErrorResponse, "description": "Trip request exceeds the size limit."},
        422: {"model": ApiErrorResponse, "description": "Invalid trip request."},
        429: {"model": ApiErrorResponse, "description": "Rate or concurrency limit reached."},
    },
)
async def create_trip(
    trip_request: TripRequest,
    request: Request,
    user: Annotated[CurrentUser, Depends(get_current_user)],
    idempotency_header: str | None = Header(default=None, alias="Idempotency-Key"),
    llm_mode: Literal["fake", "gemini"] = Header(default="fake", alias="X-LLM-Mode"),
) -> CreateTripResponse:
    """Validate and queue an owned trip run without waiting for graph execution."""
    key = idempotency_header or trip_request.idempotency_key
    if key is not None:
        key = key.strip()
        if not key or len(key) > 128:
            raise HTTPException(
                status_code=422,
                detail={"code": "invalid_idempotency_key", "message": "Idempotency-Key must be 1–128 characters."},
            )
    client_key = request.app.state.rate_limit_key_resolver(
        request, request.app.state.settings.api_trusted_proxy_count
    )
    manager: TripRunManager = request.app.state.run_manager
    try:
        record, _created = await manager.create_run(
            request=trip_request,
            user_id=user.user_id,
            access_token=user.access_token,
            idempotency_key=key,
            client_key=client_key,
            is_anonymous=user.is_anonymous,
            llm_mode=llm_mode,
        )
    except RunLimitError as exc:
        if exc.code == "persistence_unavailable":
            raise HTTPException(
                status_code=503,
                detail={"code": "persistence_unavailable", "message": "Trip storage is temporarily unavailable."},
                headers={"Retry-After": str(exc.retry_after)},
            ) from None
        if exc.code == "gemini_disabled":
            raise HTTPException(
                status_code=403,
                detail={"code": exc.code, "message": "Gemini is unavailable. Turn off AI mode to continue."},
            ) from None
        message = {
            "too_many_active_runs": "Too many trip runs are active.",
            "guest_trip_limit": "Guests can keep five trips. Delete a saved trip to continue.",
            "gemini_limit": "Gemini daily limit reached or unavailable. Turn off AI mode to continue.",
        }.get(exc.code, "Request rate limit reached.")
        raise HTTPException(
            status_code=429,
            detail={"code": exc.code, "message": message},
            headers={"Retry-After": str(exc.retry_after)},
        ) from None
    return CreateTripResponse(trip_id=record.trip_id)


@router.get(
    "/api/trips/{trip_id}/stream",
    response_class=StreamingResponse,
    response_model=None,
    tags=["trips"],
    responses={
        200: {
            "description": "Buffered, replayable server-sent trip events.",
            "content": {"text/event-stream": {"schema": {"type": "string"}}},
        },
        404: {"model": ApiErrorResponse, "description": "Trip not found."},
    },
)
async def stream_trip(
    trip_id: str,
    request: Request,
    user: Annotated[CurrentUser, Depends(get_current_user)],
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
) -> StreamingResponse:
    """Replay buffered events after Last-Event-ID, then stream until terminal."""
    manager: TripRunManager = request.app.state.run_manager
    await manager.evict_stale()
    repository = manager.repository.for_access_token(user.access_token)
    record = await manager.get_record(repository, trip_id)
    if record is None or record.user_id != user.user_id:
        raise HTTPException(
            status_code=404,
            detail={"code": "trip_not_found", "message": "Trip not found."},
        )
    try:
        cursor = int(last_event_id) if last_event_id is not None else 0
    except ValueError:
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_last_event_id", "message": "Last-Event-ID must be an integer."},
        ) from None
    if cursor < 0:
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_last_event_id", "message": "Last-Event-ID must be non-negative."},
        )

    trip_id = record.trip_id
    bus = manager.events.get(trip_id)
    if bus is None and record.status in {"queued", "running"}:
        raise HTTPException(
            status_code=404,
            detail={"code": "trip_not_found", "message": "Trip not found."},
        )
    heartbeat = manager.settings.api_sse_heartbeat_seconds

    async def event_stream() -> AsyncIterator[str]:
        nonlocal cursor
        if bus is None:
            for event in await asyncio.to_thread(repository.get_events, trip_id, cursor):
                cursor = int(event["seq"])
                yield f"id: {cursor}\nevent: {event['event_type']}\ndata: {json.dumps(event)}\n\n"
            return
        while True:
            events, terminal = await bus.read_after(cursor, heartbeat)
            if events:
                for event in events:
                    cursor = event.seq
                    yield (
                        f"id: {event.seq}\n"
                        f"event: {event.event_type}\n"
                        f"data: {event.model_dump_json()}\n\n"
                    )
                continue
            if terminal:
                break
            yield ": heartbeat\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get(
    "/api/trips/{trip_id}",
    response_model=TripStatusResponse,
    tags=["trips"],
    responses={404: {"model": ApiErrorResponse, "description": "Trip not found."}},
)
async def get_trip(
    trip_id: str,
    request: Request,
    user: Annotated[CurrentUser, Depends(get_current_user)],
) -> TripStatusResponse:
    """Return the caller-owned trip status and, when available, its final plan."""
    manager: TripRunManager = request.app.state.run_manager
    await manager.evict_stale()
    repository = manager.repository.for_access_token(user.access_token)
    record = await manager.get_record(repository, trip_id)
    if record is None or record.user_id != user.user_id:
        raise HTTPException(
            status_code=404,
            detail={"code": "trip_not_found", "message": "Trip not found."},
        )
    return TripStatusResponse(
        trip_id=record.trip_id,
        status=record.status,  # type: ignore[arg-type]
        final_plan=record.final_plan,
    )


@router.get("/api/trips", response_model=TripListResponse, tags=["trips"])
async def list_trips(
    request: Request,
    user: Annotated[CurrentUser, Depends(get_current_user)],
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
) -> TripListResponse:
    """List the caller's trips using user-scoped database access."""
    repository = request.app.state.run_manager.repository.for_access_token(user.access_token)
    rows = await asyncio.to_thread(
        repository.list_for_user, user.user_id, offset=offset, limit=limit
    )
    items = [TripListItem(trip_id=row.pop("id"), **row) for row in rows]
    return TripListResponse(items=items, offset=offset, limit=limit)


@router.delete("/api/trips/{trip_id}", status_code=204, tags=["trips"])
async def delete_trip(
    trip_id: str,
    request: Request,
    user: Annotated[CurrentUser, Depends(get_current_user)],
) -> Response:
    """Delete a caller-owned trip; inaccessible ids are indistinguishable from missing ids."""
    repository = request.app.state.run_manager.repository.for_access_token(user.access_token)
    record = await request.app.state.run_manager.get_record(repository, trip_id)
    if record is None or record.user_id != user.user_id:
        raise HTTPException(
            status_code=404,
            detail={"code": "trip_not_found", "message": "Trip not found."},
        )
    await asyncio.to_thread(repository.delete, trip_id)
    return Response(status_code=204)
