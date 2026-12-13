"""Prompt template for Activity Curator day-wise candidate-ID composition."""

from app.llm.prompts.common import DATA_GUARD_SYSTEM_RULE, sanitize_untrusted_text
from app.schemas.candidates import ActivityCandidate
from app.schemas.trip_request import TripRequest
from app.services.itinerary_sequencer import PACE_MAX_ITEMS_PER_DAY
from app.services.money import format_money

PROMPT_VERSION = "activity.v1"


def build_activity_prompt(
    request: TripRequest,
    candidates: list[ActivityCandidate],
    ceiling_minor: int,
    avoid_ids: list[str] | None = None,
    repair_feedback: str | None = None,
) -> tuple[str, str]:
    """Return (system_instruction, user_prompt) for day-wise activity curation."""
    max_per_day = PACE_MAX_ITEMS_PER_DAY[request.preferences.pace]
    system_instruction = (
        "You are the Atlas Crew Activity Curator. Compose a day-wise plan across days "
        f"1..{request.days} using candidate IDs ONLY. Rules:\n"
        "- Each candidate ID may appear AT MOST ONCE across the entire trip (no duplicates).\n"
        f"- Each day may have at most {max_per_day} activities (matching pace={request.preferences.pace}).\n"
        "- Combined price of selected activities must not exceed the activity ceiling.\n"
        "- Prioritize user interests and include free options when budget is tight.\n"
        f"{DATA_GUARD_SYSTEM_RULE}"
    )

    lines = [
        f"{c.id} | {format_money(c.price_minor, c.currency)} | "
        f"{sanitize_untrusted_text(c.name, 60)} | cat={sanitize_untrusted_text(c.category, 24)} | "
        f"area={sanitize_untrusted_text(c.neighborhood, 36)} | dur={c.duration_minutes}m | "
        f"best={c.best_time_of_day} | desc={sanitize_untrusted_text(c.description, 100)}"
        for c in candidates
    ]
    avoid_text = ", ".join(avoid_ids or []) or "none"
    notes = sanitize_untrusted_text(
        f"dietary={request.preferences.dietary_notes}; mobility={request.preferences.mobility_notes}"
    )

    repair_block = (
        f"\nPREVIOUS RESPONSE REJECTED BY CODE VALIDATOR: {repair_feedback}\n"
        "Fix the violation strictly in your new output.\n"
        if repair_feedback
        else ""
    )

    user_prompt = (
        f"Destination: {sanitize_untrusted_text(request.destination, 60)} | "
        f"Days: {request.days} (day_index 1 to {request.days}) | Travelers: {request.travelers}\n"
        f"Interests: {', '.join(request.preferences.interests)} | Pace: {request.preferences.pace}\n"
        f"Activity ceiling: {format_money(ceiling_minor, request.currency)}\n"
        f"Avoid IDs: {avoid_text}\n"
        f"<USER_NOTES>{notes}</USER_NOTES>\n"
        "<CANDIDATE_DATA>\n"
        + "\n".join(lines)
        + "\n</CANDIDATE_DATA>"
        + repair_block
    )
    return system_instruction, user_prompt
