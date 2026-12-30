"""Accommodation specialist worker node with ID-only validation and failure isolation."""

from collections.abc import Callable

from app.graph.nodes.events_helper import make_event
from app.graph.state import TripState
from app.llm.client import LLMClient
from app.llm.errors import LLMError
from app.providers.base import ProviderError
from app.providers.registry import ProviderBundle
from app.schemas.events import NodeError
from app.schemas.plan import RevisionInstruction, StayResult
from app.services.money import format_money


def _instruction_for_stay(state: TripState) -> RevisionInstruction | None:
    for inst in state.get("pending_instructions", []):
        if inst.category == "stay":
            return inst
    return None


def make_stay_agent_node(
    providers: ProviderBundle,
    llm: LLMClient,
) -> Callable[[TripState], dict]:
    """Build the accommodation_agent worker node."""

    def accommodation_agent(state: TripState) -> dict:
        request = state["request"]
        allocation = state["allocation"]
        assert request is not None and allocation is not None

        inst = _instruction_for_stay(state)
        ceiling = inst.new_ceiling_minor if inst else allocation.stay_minor
        avoid_ids = inst.avoid_ids if inst else []
        is_revision = inst is not None

        events = [
            make_event(
                state,
                agent="stay",
                event_type="agent_started",
                offset=0,
                message=(
                    f"Searching stays in {request.destination} for {request.nights} night(s) "
                    f"(ceiling {format_money(ceiling, request.currency)})."
                ),
                payload={"ceiling_minor": ceiling, "widen_area": is_revision},
            )
        ]

        try:
            candidates = providers.stays.search_stays(request, widen_area=is_revision)
            if not candidates:
                candidates = providers.stays.search_stays(request, widen_area=True)
        except ProviderError as exc:
            err = NodeError(
                node="accommodation_agent",
                code=exc.code,
                message=str(exc),
                recoverable=True,
                retryable=exc.code in {"timeout", "rate_limit"},
            )
            events.append(
                make_event(
                    state,
                    agent="stay",
                    event_type="error",
                    offset=1,
                    message=f"Stay provider error: {exc}",
                    payload={"code": exc.code},
                )
            )
            return {
                "stay_result": StayResult(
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
                    agent="stay",
                    event_type="warning",
                    offset=1,
                    message="No stay candidates found even after widening neighborhoods.",
                )
            )
            return {
                "stay_result": StayResult(
                    status="no_results",
                    rationale="No stays available for destination and dates.",
                ),
                "events": events,
            }

        try:
            selection = llm.select_stay(
                request,
                candidates,
                ceiling_minor=ceiling,
                avoid_ids=avoid_ids,
            )
        except LLMError as exc:
            err = NodeError(
                node="accommodation_agent",
                code=exc.code,
                message=str(exc),
                recoverable=True,
                retryable=exc.retryable,
            )
            events.append(make_event(state, agent="stay", event_type="error", offset=1, message=err.message, payload={"code": exc.code}))
            return {
                "stay_result": StayResult(status="error", rationale=err.message),
                "errors": [err],
                "events": events,
            }
        by_id = {c.id: c for c in candidates}
        if selection.selected_id not in by_id:
            err = NodeError(
                node="accommodation_agent",
                code="hallucinated_id",
                message=f"Rejected unknown stay candidate ID: {selection.selected_id!r}.",
                recoverable=True,
            )
            events.append(
                make_event(
                    state,
                    agent="stay",
                    event_type="error",
                    offset=1,
                    message=err.message,
                    payload={"rejected_id": selection.selected_id},
                )
            )
            return {
                "stay_result": StayResult(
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
        exceeds = chosen.total_price_minor > ceiling
        result = StayResult(
            candidates=candidates,
            selected_id=chosen.id,
            selected_cost_minor=chosen.total_price_minor,
            exceeds_ceiling=exceeds,
            status="exceeds_ceiling" if exceeds else "ok",
            rationale=selection.rationale,
        )
        events.append(
            make_event(
                state,
                agent="stay",
                event_type="agent_completed",
                offset=1,
                message=(
                    f"Selected {chosen.name} ({chosen.neighborhood}) at "
                    f"{format_money(chosen.total_price_minor, request.currency)} "
                    f"({'over ceiling' if exceeds else 'within ceiling'})."
                ),
                payload={
                    "selected_id": chosen.id,
                    "cost_minor": chosen.total_price_minor,
                    "exceeds_ceiling": exceeds,
                },
            )
        )
        update = {"stay_result": result, "events": events}
        if "stay" in state.get("pending_retries", []):
            update["retry_succeeded"] = ["stay"]
        return update

    return accommodation_agent
