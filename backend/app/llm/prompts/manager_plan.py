"""Prompt template for Manager initial budget allocation weights."""

from app.llm.prompts.common import DATA_GUARD_SYSTEM_RULE, sanitize_untrusted_text
from app.schemas.plan import FeasibilityResult
from app.schemas.trip_request import TripRequest
from app.services.money import format_money

PROMPT_VERSION = "manager_plan.v1"


def build_manager_plan_prompt(
    request: TripRequest,
    feasibility: FeasibilityResult,
) -> tuple[str, str]:
    """Return (system_instruction, user_prompt) for Manager allocation weight proposal."""
    system_instruction = (
        "You are the Atlas Crew Trip Manager. Propose percentage allocation weights "
        "(flights_pct, stay_pct, activities_pct) that sum to 100 for the spendable budget "
        "above the daily living reserve. Output JSON matching the requested schema only.\n"
        f"{DATA_GUARD_SYSTEM_RULE}"
    )

    spendable = max(0, request.budget_minor - feasibility.min_daily_living_minor)
    notes = sanitize_untrusted_text(
        f"dietary={request.preferences.dietary_notes}; mobility={request.preferences.mobility_notes}"
    )
    user_prompt = (
        f"Route: {sanitize_untrusted_text(request.origin, 60)} -> "
        f"{sanitize_untrusted_text(request.destination, 60)}\n"
        f"Nights: {request.nights}, Days: {request.days}, Travelers: {request.travelers}\n"
        f"Total budget: {format_money(request.budget_minor, request.currency)}\n"
        f"Daily living reserve (fixed): {format_money(feasibility.min_daily_living_minor, request.currency)}\n"
        f"Spendable pool: {format_money(spendable, request.currency)}\n"
        f"Floors: flights={format_money(feasibility.min_flight_minor, request.currency)}, "
        f"stay={format_money(feasibility.min_stay_minor, request.currency)}, "
        f"activities={format_money(feasibility.min_activity_minor, request.currency)}\n"
        f"Tight budget flag: {feasibility.tight_budget}\n"
        f"Preferences: pace={request.preferences.pace}, "
        f"stay_type={request.preferences.stay_type}, "
        f"priority={request.preferences.priority_category or 'none'}, "
        f"interests={','.join(request.preferences.interests)}\n"
        f"<USER_NOTES>{notes}</USER_NOTES>\n"
        "Return integer percentages flights_pct, stay_pct, activities_pct summing to 100."
    )
    return system_instruction, user_prompt
