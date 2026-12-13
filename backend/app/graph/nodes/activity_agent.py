"""Activity curator worker node with ID-only validation and failure isolation."""

from collections.abc import Callable

from app.graph.nodes.events_helper import make_event
from app.graph.state import TripState
from app.llm.client import LLMClient
from app.providers.base import ProviderError
from app.providers.registry import ProviderBundle
from app.schemas.events import NodeError
from app.schemas.plan import ActivityResult, RevisionInstruction
from app.services.itinerary_sequencer import sequence_itinerary
from app.services.money import format_money


def _instruction_for_activities(state: TripState) -> RevisionInstruction | None:
    for inst in state.get("pending_instructions", []):
        if inst.category == "activities":
            return inst
    return None


def make_activity_agent_node(
    providers: ProviderBundle,
    llm: LLMClient,
) -> Callable[[TripState], dict]:
    """Build the activity_agent worker node."""

    def activity_agent(state: TripState) -> dict:
        request = state["request"]
        allocation = state["allocation"]
        assert request is not None and allocation is not None

        inst = _instruction_for_activities(state)
        ceiling = inst.new_ceiling_minor if inst else allocation.activities_minor
        avoid_ids = inst.avoid_ids if inst else []

        events = [
            make_event(
                state,
                agent="activity",
                event_type="agent_started",
                offset=0,
                message=(
                    f"Curating {request.days}-day activities in {request.destination} "
                    f"(ceiling {format_money(ceiling, request.currency)})."
                ),
                payload={"ceiling_minor": ceiling},
            )
        ]

        try:
            candidates = providers.places.search_activities(request)
        except ProviderError as exc:
            err = NodeError(
                node="activity_agent",
                code=exc.code,
                message=str(exc),
                recoverable=True,
            )
            events.append(
                make_event(
                    state,
                    agent="activity",
                    event_type="error",
                    offset=1,
                    message=f"Places provider error: {exc}",
                    payload={"code": exc.code},
                )
            )
            return {
                "activity_result": ActivityResult(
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
                    agent="activity",
                    event_type="warning",
                    offset=1,
                    message="No activity candidates returned by provider.",
                )
            )
            return {
                "activity_result": ActivityResult(
                    status="no_results",
                    rationale="No activities available for destination.",
                ),
                "events": events,
            }

        selection = llm.curate_activities(
            request,
            candidates,
            ceiling_minor=ceiling,
            avoid_ids=avoid_ids,
        )
        by_id = {c.id: c for c in candidates}
        unknown_ids = [cid for cid in selection.selected_ids if cid not in by_id]
        if unknown_ids:
            err = NodeError(
                node="activity_agent",
                code="hallucinated_id",
                message=f"Rejected unknown activity candidate ID(s): {unknown_ids!r}.",
                recoverable=True,
            )
            events.append(
                make_event(
                    state,
                    agent="activity",
                    event_type="error",
                    offset=1,
                    message=err.message,
                    payload={"rejected_ids": unknown_ids},
                )
            )
            return {
                "activity_result": ActivityResult(
                    candidates=candidates,
                    day_plans=[],
                    total_cost_minor=0,
                    status="error",
                    rationale=err.message,
                ),
                "errors": [err],
                "events": events,
            }

        chosen = [by_id[cid] for cid in selection.selected_ids]
        total_cost = sum(c.price_minor for c in chosen)
        day_plans = sequence_itinerary(request, chosen, selected_stay=None, selected_flight=None)
        exceeds = total_cost > ceiling

        result = ActivityResult(
            candidates=candidates,
            day_plans=day_plans,
            total_cost_minor=total_cost,
            exceeds_ceiling=exceeds,
            status="exceeds_ceiling" if exceeds else "ok",
            rationale=selection.rationale,
        )
        events.append(
            make_event(
                state,
                agent="activity",
                event_type="agent_completed",
                offset=1,
                message=(
                    f"Curated {len(chosen)} activities across {len(day_plans)} day(s) at "
                    f"{format_money(total_cost, request.currency)} "
                    f"({'over ceiling' if exceeds else 'within ceiling'})."
                ),
                payload={
                    "selected_ids": [c.id for c in chosen],
                    "cost_minor": total_cost,
                    "exceeds_ceiling": exceeds,
                },
            )
        )
        return {"activity_result": result, "events": events}

    return activity_agent
