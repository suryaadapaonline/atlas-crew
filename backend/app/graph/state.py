"""Typed LangGraph TripState schema with single-writer fields and append-only reducers."""

import operator
from typing import Annotated, Any, TypedDict

from app.schemas.events import AgentEvent, NodeError
from app.schemas.plan import (
    ActivityResult,
    BudgetReport,
    CategoryAllocation,
    CategoryName,
    FeasibilityResult,
    FinalPlan,
    FlightResult,
    OptimizerAdvice,
    RevisionInstruction,
    RevisionRecord,
    StayResult,
    TripStatus,
)
from app.schemas.trip_request import TripRequest


class TripState(TypedDict, total=False):
    """
    Shared state across the Atlas Crew LangGraph state machine.

    Ownership rules:
    - Append-only fields (`events`, `errors`, `revision_history`) use `operator.add`.
    - Every other field has a strict single writer (or init-only) to guarantee zero
      parallel write conflicts during fan-out.
    """

    trip_id: str
    user_id: str
    raw_request: dict[str, Any] | None
    request: TripRequest | None
    status: TripStatus
    feasibility: FeasibilityResult | None
    allocation: CategoryAllocation | None
    flight_result: FlightResult | None
    stay_result: StayResult | None
    activity_result: ActivityResult | None
    budget_report: BudgetReport | None
    optimizer_advice: OptimizerAdvice | None
    pending_instructions: list[RevisionInstruction]
    revision_count: int
    revision_history: Annotated[list[RevisionRecord], operator.add]
    events: Annotated[list[AgentEvent], operator.add]
    errors: Annotated[list[NodeError], operator.add]
    retry_counts: dict[str, int]
    pending_retries: list[CategoryName]
    retry_succeeded: Annotated[list[CategoryName], operator.add]
    slack_pass_done: bool
    slack_pass_warning: str | None
    final_plan: FinalPlan | None
