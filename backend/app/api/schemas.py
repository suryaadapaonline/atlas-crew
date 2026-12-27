"""Typed public API response models."""

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.plan import FinalPlan
from app.schemas.trip_request import CurrencyCode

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


class TripListItem(BaseModel):
    trip_id: str
    title: str | None = None
    origin: str
    destination: str
    start_date: date
    end_date: date
    status: RunStatus
    budget_minor: int
    currency: CurrencyCode
    total_cost_minor: int | None = None
    created_at: datetime | None = None


class TripListResponse(BaseModel):
    items: list[TripListItem]
    offset: int
    limit: int


class ApiError(BaseModel):
    code: str
    message: str
    details: list[dict[str, Any]] = Field(default_factory=list)


class ApiErrorResponse(BaseModel):
    error: ApiError
