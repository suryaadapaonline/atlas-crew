"""Prompt template for Manager Finalize narrative summary."""

from app.llm.prompts.common import DATA_GUARD_SYSTEM_RULE, sanitize_untrusted_text
from app.schemas.candidates import FlightCandidate, StayCandidate
from app.schemas.plan import BudgetReport, RevisionRecord, TripStatus
from app.schemas.trip_request import TripRequest
from app.services.money import format_money

PROMPT_VERSION = "manager_finalize.v1"


def build_finalize_prompt(
    request: TripRequest,
    status: TripStatus,
    selected_flight: FlightCandidate | None,
    selected_stay: StayCandidate | None,
    budget_report: BudgetReport | None,
    revision_history: list[RevisionRecord],
) -> tuple[str, str]:
    """Return (system_instruction, user_prompt) for verified-facts summary generation."""
    cur = request.currency
    system_instruction = (
        "You are the Atlas Crew Trip Manager writing a concise 2-3 sentence executive summary "
        "of the finalized trip. Use ONLY the verified facts and exact formatted monetary values "
        "provided below—do NOT invent, round, or recalculate any currency amounts.\n"
        f"{DATA_GUARD_SYSTEM_RULE}"
    )

    flight_line = (
        f"{sanitize_untrusted_text(selected_flight.airline, 40)} ({selected_flight.flight_number}), "
        f"{selected_flight.stops} stop(s), {format_money(selected_flight.price_minor, cur)}"
        if selected_flight
        else "none"
    )
    stay_line = (
        f"{sanitize_untrusted_text(selected_stay.name, 60)} in "
        f"{sanitize_untrusted_text(selected_stay.neighborhood, 40)}, "
        f"{format_money(selected_stay.total_price_minor, cur)}"
        if selected_stay
        else "none"
    )
    if budget_report is not None:
        budget_block = (
            f"Flights: {format_money(budget_report.flights_minor, cur)}, "
            f"Stay: {format_money(budget_report.stay_minor, cur)}, "
            f"Activities: {format_money(budget_report.activities_minor, cur)}, "
            f"Daily living: {format_money(budget_report.daily_living_minor, cur)}, "
            f"Total: {format_money(budget_report.total_minor, cur)}, "
            f"Budget: {format_money(budget_report.budget_minor, cur)}, "
            f"Remaining: {format_money(budget_report.remaining_minor, cur)}, "
            f"Overrun: {format_money(budget_report.overrun_minor, cur)}"
        )
    else:
        budget_block = f"Budget: {format_money(request.budget_minor, cur)}"

    user_prompt = (
        f"Trip: {sanitize_untrusted_text(request.origin, 60)} -> "
        f"{sanitize_untrusted_text(request.destination, 60)}, {request.nights} night(s), "
        f"{request.travelers} traveler(s)\n"
        f"Final status: {status} | Revisions: {len(revision_history)}\n"
        f"Flight: {flight_line}\n"
        f"Stay: {stay_line}\n"
        f"Verified costs: {budget_block}"
    )
    return system_instruction, user_prompt
