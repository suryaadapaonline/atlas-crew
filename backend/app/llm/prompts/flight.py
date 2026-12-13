"""Prompt template for Flight Specialist candidate-ID ranking."""

from app.llm.prompts.common import DATA_GUARD_SYSTEM_RULE, sanitize_untrusted_text
from app.schemas.candidates import FlightCandidate
from app.schemas.trip_request import TripRequest
from app.services.money import format_money

PROMPT_VERSION = "flight.v1"


def build_flight_prompt(
    request: TripRequest,
    candidates: list[FlightCandidate],
    ceiling_minor: int,
    avoid_ids: list[str] | None = None,
) -> tuple[str, str]:
    """Return (system_instruction, user_prompt) with compact delimited flight candidates."""
    system_instruction = (
        "You are the Atlas Crew Flight Specialist. Rank the available flight candidate IDs "
        "from best to worst for the traveler's budget ceiling and preferences. Prefer options "
        "within the ceiling; if none fit, rank the cheapest viable options first. "
        "Return JSON with ranked_ids (candidate IDs only) and a brief rationale.\n"
        f"{DATA_GUARD_SYSTEM_RULE}"
    )

    lines = [
        f"{c.id} | {format_money(c.price_minor, c.currency)} | {sanitize_untrusted_text(c.airline, 40)} "
        f"{sanitize_untrusted_text(c.flight_number, 16)} | stops={c.stops} | dur={c.duration_minutes}m | "
        f"dep={c.depart_at:%Y-%m-%d %H:%M} | ret={c.return_at:%Y-%m-%d %H:%M} | "
        f"cabin={c.cabin_class} | refundable={c.is_refundable}"
        for c in candidates
    ]
    avoid_text = ", ".join(avoid_ids or []) or "none"

    user_prompt = (
        f"Route: {sanitize_untrusted_text(request.origin, 60)} -> "
        f"{sanitize_untrusted_text(request.destination, 60)} | Travelers: {request.travelers}\n"
        f"Flight ceiling: {format_money(ceiling_minor, request.currency)}\n"
        f"Avoid previously rejected IDs if alternatives exist: {avoid_text}\n"
        "<CANDIDATE_DATA>\n"
        + "\n".join(lines)
        + "\n</CANDIDATE_DATA>"
    )
    return system_instruction, user_prompt
