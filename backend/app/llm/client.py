"""LLMClient protocol and structured selection output contracts."""

from typing import Protocol, runtime_checkable

from pydantic import BaseModel, Field, model_validator

from app.schemas.candidates import ActivityCandidate, FlightCandidate, StayCandidate
from app.schemas.events import LLMMetrics
from app.schemas.plan import (
    BudgetReport,
    CategoryAllocation,
    FeasibilityResult,
    OptimizerAdvice,
    RevisionRecord,
    TripStatus,
)
from app.schemas.trip_request import TripRequest


class AllocationWeights(BaseModel):
    """Manager-proposed percentage split across spendable trip categories."""

    flights_pct: int = Field(ge=5, le=85)
    stay_pct: int = Field(ge=5, le=85)
    activities_pct: int = Field(ge=5, le=85)
    rationale: str = ""

    @model_validator(mode="after")
    def validate_sum_is_100(self) -> "AllocationWeights":
        if self.flights_pct + self.stay_pct + self.activities_pct != 100:
            raise ValueError("flights_pct + stay_pct + activities_pct must sum to 100.")
        return self


class FlightSelection(BaseModel):
    """Candidate-ID ranked selection returned by LLM for flights."""

    ranked_ids: list[str] = Field(min_length=1)
    rationale: str = ""

    @property
    def selected_id(self) -> str:
        return self.ranked_ids[0]


class StaySelection(BaseModel):
    """Candidate-ID ranked selection returned by LLM for accommodation."""

    ranked_ids: list[str] = Field(min_length=1)
    rationale: str = ""

    @property
    def selected_id(self) -> str:
        return self.ranked_ids[0]


class DayActivitySelection(BaseModel):
    """Single day's curated activity candidate IDs."""

    day_index: int = Field(ge=1)
    candidate_ids: list[str] = Field(default_factory=list)


class ActivitySelection(BaseModel):
    """Day-wise candidate-ID selection returned by LLM for activities."""

    day_plans: list[DayActivitySelection] = Field(default_factory=list)
    rationale: str = ""

    @property
    def selected_ids(self) -> list[str]:
        return [cid for day in self.day_plans for cid in day.candidate_ids]


class NarrativeSummary(BaseModel):
    """Executive summary text returned by Manager Finalize."""

    summary: str = Field(min_length=10, max_length=800)


@runtime_checkable
class LLMClient(Protocol):
    """Swappable LLM interface (FakeLLM in tests/M2, GeminiClient in M3+)."""

    def propose_allocation_weights(
        self,
        request: TripRequest,
        feasibility: FeasibilityResult,
    ) -> AllocationWeights:
        """Propose spendable budget allocation percentages across categories."""
        ...

    def select_flight(
        self,
        request: TripRequest,
        candidates: list[FlightCandidate],
        ceiling_minor: int,
        avoid_ids: list[str] | None = None,
    ) -> FlightSelection:
        """Rank flight candidates by ID."""
        ...

    def select_stay(
        self,
        request: TripRequest,
        candidates: list[StayCandidate],
        ceiling_minor: int,
        avoid_ids: list[str] | None = None,
    ) -> StaySelection:
        """Rank stay candidates by ID."""
        ...

    def curate_activities(
        self,
        request: TripRequest,
        candidates: list[ActivityCandidate],
        ceiling_minor: int,
        avoid_ids: list[str] | None = None,
        repair_feedback: str | None = None,
    ) -> ActivitySelection:
        """Compose day-wise activity selections using candidate IDs only."""
        ...

    def advise_budget_revision(
        self,
        request: TripRequest,
        report: BudgetReport,
        allocation: CategoryAllocation,
        feasibility: FeasibilityResult,
        revision_no: int,
    ) -> OptimizerAdvice:
        """Propose structured category ceiling adjustments to resolve overrun."""
        ...

    def summarize_plan(
        self,
        request: TripRequest,
        status: TripStatus,
        selected_flight: FlightCandidate | None,
        selected_stay: StayCandidate | None,
        budget_report: BudgetReport | None,
        revision_history: list[RevisionRecord],
    ) -> str:
        """Produce a concise executive summary for the final itinerary."""
        ...

    def get_metrics(self) -> list[LLMMetrics]:
        """Return recorded per-call LLM metrics for this run."""
        ...
