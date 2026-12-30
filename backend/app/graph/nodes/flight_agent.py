"""Flight specialist worker node with ID-only validation and failure isolation."""

from collections.abc import Callable

from app.graph.nodes.events_helper import make_event
from app.graph.state import TripState
from app.llm.client import LLMClient
from app.llm.errors import LLMError
from app.providers.base import ProviderError
from app.providers.registry import ProviderBundle
from app.schemas.events import NodeError
from app.schemas.plan import FlightResult, RevisionInstruction
from app.services.money import format_money


def _instruction_for_flights(state: TripState) -> RevisionInstruction | None:
    for inst in state.get("pending_instructions", []):
        if inst.category == "flights":
            return inst
    return None


def make_flight_agent_node(
    providers: ProviderBundle,
    llm: LLMClient,
) -> Callable[[TripState], dict]:
    """Build the flight_agent worker node."""

    def flight_agent(state: TripState) -> dict:
        request = state["request"]
        allocation = state["allocation"]
        assert request is not None and allocation is not None

        inst = _instruction_for_flights(state)
        ceiling = inst.new_ceiling_minor if inst else allocation.flights_minor
        avoid_ids = inst.avoid_ids if inst else []
        allow_layovers = inst is not None

        events = [
            make_event(
                state,
                agent="flight",
                event_type="agent_started",
                offset=0,
                message=(
                    f"Searching {'flexible/layover' if allow_layovers else 'nonstop'} flights "
                    f"{request.origin} -> {request.destination} "
                    f"(ceiling {format_money(ceiling, request.currency)})."
                ),
                payload={"ceiling_minor": ceiling, "allow_layovers": allow_layovers},
            )
        ]

        try:
            candidates = providers.flights.search_flights(
                request,
                allow_layovers=allow_layovers,
            )
            if not candidates and not allow_layovers:
                candidates = providers.flights.search_flights(request, allow_layovers=True)
            if not candidates:
                candidates = providers.flights.search_flights(
                    request,
                    allow_layovers=True,
                    widen_days=1,
                )
        except ProviderError as exc:
            err = NodeError(
                node="flight_agent",
                code=exc.code,
                message=str(exc),
                recoverable=True,
                retryable=exc.code in {"timeout", "rate_limit"},
            )
            events.append(
                make_event(
                    state,
                    agent="flight",
                    event_type="error",
                    offset=1,
                    message=f"Flight provider error: {exc}",
                    payload={"code": exc.code},
                )
            )
            return {
                "flight_result": FlightResult(
                    status="error",
                    rationale=f"Provider failure ({exc.code}): {exc}",
                ),
                "errors": [err],
                "events": events,
            }

        if not candidates:
            events.append(
                make_event(
                    state,
                    agent="flight",
                    event_type="warning",
                    offset=1,
                    message="No flight candidates found even after widening dates by ±1 day.",
                )
            )
            return {
                "flight_result": FlightResult(
                    status="no_results",
                    rationale="No flights available for route and dates.",
                ),
                "events": events,
            }

        try:
            selection = llm.select_flight(
                request,
                candidates,
                ceiling_minor=ceiling,
                avoid_ids=avoid_ids,
            )
        except LLMError as exc:
            err = NodeError(
                node="flight_agent",
                code=exc.code,
                message=str(exc),
                recoverable=True,
                retryable=exc.retryable,
            )
            events.append(make_event(state, agent="flight", event_type="error", offset=1, message=err.message, payload={"code": exc.code}))
            return {
                "flight_result": FlightResult(status="error", rationale=err.message),
                "errors": [err],
                "events": events,
            }
        by_id = {c.id: c for c in candidates}
        if selection.selected_id not in by_id:
            err = NodeError(
                node="flight_agent",
                code="hallucinated_id",
                message=f"Rejected unknown flight candidate ID: {selection.selected_id!r}.",
                recoverable=True,
            )
            events.append(
                make_event(
                    state,
                    agent="flight",
                    event_type="error",
                    offset=1,
                    message=err.message,
                    payload={"rejected_id": selection.selected_id},
                )
            )
            return {
                "flight_result": FlightResult(
                    candidates=candidates,
                    selected_id=None,
                    selected_cost_minor=0,
                    status="error",
                    rationale=err.message,
                ),
                "errors": [err],
                "events": events,
            }

        chosen = by_id[selection.selected_id]
        exceeds = chosen.price_minor > ceiling
        result = FlightResult(
            candidates=candidates,
            selected_id=chosen.id,
            selected_cost_minor=chosen.price_minor,
            exceeds_ceiling=exceeds,
            status="exceeds_ceiling" if exceeds else "ok",
            rationale=selection.rationale,
        )
        events.append(
            make_event(
                state,
                agent="flight",
                event_type="agent_completed",
                offset=1,
                message=(
                    f"Selected {chosen.airline} {chosen.flight_number} at "
                    f"{format_money(chosen.price_minor, request.currency)} "
                    f"({'over ceiling' if exceeds else 'within ceiling'})."
                ),
                payload={
                    "selected_id": chosen.id,
                    "cost_minor": chosen.price_minor,
                    "exceeds_ceiling": exceeds,
                },
            )
        )
        update = {"flight_result": result, "events": events}
        if "flights" in state.get("pending_retries", []):
            update["retry_succeeded"] = ["flights"]
        return update

    return flight_agent
