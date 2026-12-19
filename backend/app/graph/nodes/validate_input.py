"""Input validation node with injectable clock for deterministic date checks."""

from collections.abc import Callable
from datetime import date

from app.graph.nodes.events_helper import make_event
from app.graph.state import TripState
from app.schemas.trip_request import TripRequest
from app.services.money import format_money


def make_validate_input_node(
    clock: Callable[[], date] = date.today,
) -> Callable[[TripState], dict]:
    """Build the validate_input graph node with an injectable date clock."""

    def validate_input(state: TripState) -> dict:
        today = clock()
        raw = state.get("raw_request")
        existing = state.get("request")

        if raw is not None:
            request = TripRequest.model_validate(raw, context={"today": today})
        elif existing is not None:
            request = TripRequest.model_validate(
                existing.model_dump(),
                context={"today": today},
            )
        else:
            raise ValueError("TripState must include either 'request' or 'raw_request'.")

        event = make_event(
            state,
            agent="system",
            event_type="run_started",
            message=(
                f"Planning {request.nights}-night trip {request.origin} -> {request.destination} "
                f"with budget {format_money(request.budget_minor, request.currency)}."
            ),
            payload={
                "origin": request.origin,
                "destination": request.destination,
                "nights": request.nights,
                "budget_minor": request.budget_minor,
                "currency": request.currency,
            },
        )
        return {
            "request": request,
            "status": "running",
            "revision_count": 0,
            "pending_instructions": [],
            "slack_pass_done": False,
            "events": [event],
        }

    return validate_input
