"""Prompt template for Accommodation Specialist candidate-ID ranking."""

from app.llm.prompts.common import DATA_GUARD_SYSTEM_RULE, sanitize_untrusted_text
from app.schemas.candidates import StayCandidate
from app.schemas.trip_request import TripRequest
from app.services.money import format_money

PROMPT_VERSION = "stay.v1"


def build_stay_prompt(
    request: TripRequest,
    candidates: list[StayCandidate],
    ceiling_minor: int,
    avoid_ids: list[str] | None = None,
) -> tuple[str, str]:
    """Return (system_instruction, user_prompt) with compact delimited stay candidates."""
    system_instruction = (
        "You are the Atlas Crew Accommodation Specialist. Rank the available stay candidate IDs "
        "from best to worst for the traveler's ceiling, stay_type preference, and rating. "
        "Prefer options at or below the ceiling; if none fit, rank cheapest first. "
        "Return JSON with ranked_ids (candidate IDs only) and a brief rationale.\n"
        f"{DATA_GUARD_SYSTEM_RULE}"
    )

    lines = [
        f"{c.id} | total={format_money(c.total_price_minor, c.currency)} | "
        f"nightly={format_money(c.nightly_rate_minor, c.currency)} | "
        f"{sanitize_untrusted_text(c.name, 60)} | type={c.stay_type} | "
        f"area={sanitize_untrusted_text(c.neighborhood, 40)} | rating={c.rating} | "
        f"amenities={sanitize_untrusted_text(','.join(c.amenities), 60)}"
        for c in candidates
    ]
    avoid_text = ", ".join(avoid_ids or []) or "none"
    notes = sanitize_untrusted_text(request.preferences.mobility_notes)

    user_prompt = (
        f"Destination: {sanitize_untrusted_text(request.destination, 60)} | "
        f"Nights: {request.nights} | Preferred stay_type: {request.preferences.stay_type}\n"
        f"Stay ceiling: {format_money(ceiling_minor, request.currency)}\n"
        f"Avoid previously rejected IDs if alternatives exist: {avoid_text}\n"
        f"<USER_NOTES>mobility={notes}</USER_NOTES>\n"
        "<CANDIDATE_DATA>\n"
        + "\n".join(lines)
        + "\n</CANDIDATE_DATA>"
    )
    return system_instruction, user_prompt
