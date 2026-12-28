"""Planning state, budget report, revision, and final itinerary schemas."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.candidates import ActivityCandidate, FlightCandidate, StayCandidate
from app.schemas.trip_request import CurrencyCode

TripStatus = Literal[
    "queued",
    "running",
    "completed",
    "infeasible",
    "over_budget",
    "degraded",
    "failed",
]
AgentStatus = Literal["ok", "no_results", "exceeds_ceiling", "error"]
CategoryName = Literal["flights", "stay", "activities"]


class CategoryAllocation(BaseModel):
    """Per-category spending ceilings in trip currency minor units."""

    flights_minor: int = Field(ge=0)
    stay_minor: int = Field(ge=0)
    activities_minor: int = Field(ge=0)
    daily_living_floor_minor: int = Field(
        default=0,
        ge=0,
        description="Reserved baseline for local transit and basic meals.",
    )

    @property
    def total_minor(self) -> int:
        return (
            self.flights_minor
            + self.stay_minor
            + self.activities_minor
            + self.daily_living_floor_minor
        )


class FeasibilityResult(BaseModel):
    """Deterministic pre-LLM floor check result."""

    feasible: bool
    floor_cost_minor: int = Field(ge=0)
    min_flight_minor: int = Field(ge=0)
    min_stay_minor: int = Field(ge=0)
    min_activity_minor: int = Field(ge=0)
    min_daily_living_minor: int = Field(ge=0)
    shortfall_minor: int = Field(ge=0)
    tight_budget: bool = False
    suggestions: list[str] = Field(default_factory=list)


class FlightResult(BaseModel):
    """Output produced by the Flight Specialist agent."""

    candidates: list[FlightCandidate] = Field(default_factory=list)
    selected_id: str | None = None
    selected_cost_minor: int = Field(default=0, ge=0)
    exceeds_ceiling: bool = False
    status: AgentStatus = "ok"
    rationale: str = ""


class StayResult(BaseModel):
    """Output produced by the Accommodation Specialist agent."""

    candidates: list[StayCandidate] = Field(default_factory=list)
    selected_id: str | None = None
    selected_cost_minor: int = Field(default=0, ge=0)
    exceeds_ceiling: bool = False
    status: AgentStatus = "ok"
    rationale: str = ""


class ActivityItem(BaseModel):
    """Scheduled activity slot inside a DayPlan."""

    candidate_id: str
    name: str
    category: str
    neighborhood: str
    lat: float
    lon: float
    slot: Literal["morning", "afternoon", "evening"]
    start_time: str = Field(description="Local wall-clock HH:MM in the parent DayPlan timezone.")
    end_time: str = Field(description="Local wall-clock HH:MM in the parent DayPlan timezone.")
    duration_minutes: int = Field(gt=0)
    cost_minor: int = Field(ge=0)
    notes: str = ""
    source: str = "mock"


class DayPlan(BaseModel):
    """Single day of the trip itinerary."""

    day_index: int = Field(ge=1)
    date: date
    timezone: str = Field(
        default="Etc/UTC",
        description="IANA timezone for all ActivityItem start_time/end_time values on this day.",
    )
    theme: str
    items: list[ActivityItem] = Field(default_factory=list)
    day_cost_minor: int = Field(default=0, ge=0)


class ActivityResult(BaseModel):
    """Output produced by the Activity Curator agent."""

    candidates: list[ActivityCandidate] = Field(default_factory=list)
    selected_ids: list[str] = Field(default_factory=list)
    day_plans: list[DayPlan] = Field(default_factory=list)
    total_cost_minor: int = Field(default=0, ge=0)
    exceeds_ceiling: bool = False
    status: AgentStatus = "ok"
    rationale: str = ""


class BudgetReport(BaseModel):
    """Deterministic budget evaluation produced by budget_check."""

    currency: CurrencyCode
    flights_minor: int = Field(ge=0)
    stay_minor: int = Field(ge=0)
    activities_minor: int = Field(ge=0)
    daily_living_minor: int = Field(ge=0)
    total_minor: int = Field(ge=0)
    budget_minor: int = Field(ge=0)
    overrun_minor: int = Field(ge=0)
    remaining_minor: int = Field(ge=0)
    within_budget: bool
    per_category_slack: dict[CategoryName, int]


class RevisionSuggestion(BaseModel):
    """Single category reduction suggestion from the Budget Optimizer LLM."""

    category: CategoryName
    action: str
    estimated_saving_minor: int = Field(ge=0)
    rationale: str


class OptimizerAdvice(BaseModel):
    """Structured advice returned by budget_optimizer (validated by Manager)."""

    overrun_minor: int = Field(ge=0)
    suggestions: list[RevisionSuggestion] = Field(default_factory=list)
    recommended_ceilings: CategoryAllocation


class RevisionInstruction(BaseModel):
    """Validated directive sent from Manager to a targeted worker agent."""

    category: CategoryName
    new_ceiling_minor: int = Field(ge=0)
    reason: str
    keep_if_still_valid: bool = True
    avoid_ids: list[str] = Field(default_factory=list)


class RevisionRecord(BaseModel):
    """Audit trail entry for a single budget revision round."""

    revision_no: int = Field(ge=1)
    total_before_minor: int = Field(ge=0)
    total_after_minor: int | None = Field(default=None, ge=0)
    targeted_categories: list[CategoryName]
    instructions: list[RevisionInstruction]
    used_fallback_rule: bool = False
    timestamp: datetime


class FinalPlan(BaseModel):
    """Complete trip plan returned to the user and persisted in Supabase."""

    trip_id: str
    status: TripStatus
    currency: CurrencyCode
    summary: str
    selected_flight: FlightCandidate | None = None
    selected_stay: StayCandidate | None = None
    day_plans: list[DayPlan] = Field(default_factory=list)
    budget_report: BudgetReport | None = None
    feasibility: FeasibilityResult | None = None
    revision_count: int = Field(default=0, ge=0)
    revision_history: list[RevisionRecord] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    development_details: list[dict[str, str | int | None]] = Field(default_factory=list)
    suggestions: list[str] = Field(default_factory=list)
