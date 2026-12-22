"""Typed public API response models."""

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.plan import FinalPlan

RunStatus = Literal[
    "queued",
    "running",
    "completed",
    "infeasible",
    "over_budget",
    "degraded",
    "failed",
]


class HealthResponse(BaseModel):
    status: Literal["ok"]
    env: str
    provider_mode: str
    llm_mode: str


class CreateTripResponse(BaseModel):
    trip_id: str


class TripStatusResponse(BaseModel):
    trip_id: str
    status: RunStatus
    final_plan: FinalPlan | None = None


class ApiError(BaseModel):
    code: str
    message: str
    details: list[dict[str, Any]] = Field(default_factory=list)


class ApiErrorResponse(BaseModel):
    error: ApiError
