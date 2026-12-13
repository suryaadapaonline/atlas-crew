"""Prompt template for Budget Optimizer trade-off advice."""

from app.llm.prompts.common import DATA_GUARD_SYSTEM_RULE
from app.schemas.plan import BudgetReport, CategoryAllocation, FeasibilityResult
from app.schemas.trip_request import TripRequest
from app.services.money import format_money

PROMPT_VERSION = "optimizer.v1"


def build_optimizer_prompt(
    request: TripRequest,
    report: BudgetReport,
    allocation: CategoryAllocation,
    feasibility: FeasibilityResult,
    revision_no: int,
) -> tuple[str, str]:
    """Return (system_instruction, user_prompt) for structured OptimizerAdvice."""
    cur = request.currency
    system_instruction = (
        "You are the Atlas Crew Budget Optimizer. Propose structured category ceiling "
        "adjustments to eliminate the budget overrun. Every recommended ceiling MUST be "
        "at least its category floor, daily_living_floor_minor must stay exact, and the sum "
        "of flights_minor + stay_minor + activities_minor + daily_living_floor_minor "
        "must be <= budget_minor. All monetary fields in recommended_ceilings and "
        "estimated_saving_minor are integer minor units.\n"
        f"{DATA_GUARD_SYSTEM_RULE}"
    )

    user_prompt = (
        f"Revision round: {revision_no} | Currency: {cur}\n"
        f"Total budget_minor: {report.budget_minor} ({format_money(report.budget_minor, cur)})\n"
        f"Current total_minor: {report.total_minor} ({format_money(report.total_minor, cur)})\n"
        f"Overrun_minor: {report.overrun_minor} ({format_money(report.overrun_minor, cur)})\n"
        f"Current spend minor units: flights={report.flights_minor}, stay={report.stay_minor}, "
        f"activities={report.activities_minor}, daily_living={report.daily_living_minor}\n"
        f"Current ceilings minor units: flights={allocation.flights_minor}, stay={allocation.stay_minor}, "
        f"activities={allocation.activities_minor}, daily_living_floor_minor={feasibility.min_daily_living_minor}\n"
        f"Category floors minor units: flights>={feasibility.min_flight_minor}, "
        f"stay>={feasibility.min_stay_minor}, activities>={feasibility.min_activity_minor}\n"
        f"User priority category (protect longest if possible): "
        f"{request.preferences.priority_category or 'none'}"
    )
    return system_instruction, user_prompt
