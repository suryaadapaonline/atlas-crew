"""Deterministic pre-LLM feasibility probe node."""

from collections.abc import Callable

from app.graph.nodes.events_helper import make_event
from app.graph.state import TripState
from app.providers.base import ProviderError
from app.providers.registry import ProviderBundle
from app.schemas.events import NodeError
from app.services.budget_math import (
    compute_daily_living_floor,
    evaluate_feasibility,
    minimum_activity_floor_minor,
)
from app.services.money import format_money


def make_feasibility_probe_node(
    providers: ProviderBundle,
) -> Callable[[TripState], dict]:
    """Build the feasibility_probe node that checks floor costs before LLM calls."""

    def feasibility_probe(state: TripState) -> dict:
        request = state["request"]
        assert request is not None

        events = []
        errors: list[NodeError] = []

        min_flight = 0
        try:
            flights = providers.flights.search_flights(request, allow_layovers=True)
            if flights:
                min_flight = min(f.price_minor for f in flights)
        except ProviderError as exc:
            errors.append(
                NodeError(
                    node="feasibility_probe",
                    code=exc.code,
                    message=str(exc),
                    recoverable=True,
                )
            )
            events.append(
                make_event(
                    state,
                    agent="system",
                    event_type="error",
                    offset=len(events),
                    message=f"Flight probe degraded: {exc}",
                    payload={"code": exc.code},
                )
            )

        min_stay = 0
        try:
            stays = providers.stays.search_stays(request, widen_area=True)
            if stays:
                min_stay = min(s.total_price_minor for s in stays)
        except ProviderError as exc:
            errors.append(
                NodeError(
                    node="feasibility_probe",
                    code=exc.code,
                    message=str(exc),
                    recoverable=True,
                )
            )
            events.append(
                make_event(
                    state,
                    agent="system",
                    event_type="error",
                    offset=len(events),
                    message=f"Stay probe degraded: {exc}",
                    payload={"code": exc.code},
                )
            )

        min_activity = 0
        try:
            activities = providers.places.search_activities(request)
            min_activity = minimum_activity_floor_minor(request, activities)
        except ProviderError as exc:
            errors.append(
                NodeError(
                    node="feasibility_probe",
                    code=exc.code,
                    message=str(exc),
                    recoverable=True,
                )
            )
            events.append(
                make_event(
                    state,
                    agent="system",
                    event_type="error",
                    offset=len(events),
                    message=f"Activity probe degraded: {exc}",
                    payload={"code": exc.code},
                )
            )

        living_floor = compute_daily_living_floor(
            request.days,
            request.travelers,
            request.currency,
        )
        feasibility = evaluate_feasibility(
            request,
            min_flight_minor=min_flight,
            min_stay_minor=min_stay,
            min_activity_minor=min_activity,
            daily_living_floor_minor=living_floor,
        )

        events.append(
            make_event(
                state,
                agent="manager",
                event_type="feasibility_result",
                offset=len(events),
                message=(
                    f"Feasibility probe: floor={format_money(feasibility.floor_cost_minor, request.currency)} "
                    f"vs budget={format_money(request.budget_minor, request.currency)} "
                    f"({'feasible' if feasibility.feasible else 'infeasible'})."
                ),
                payload={
                    "feasible": feasibility.feasible,
                    "floor_cost_minor": feasibility.floor_cost_minor,
                    "shortfall_minor": feasibility.shortfall_minor,
                    "tight_budget": feasibility.tight_budget,
                },
            )
        )

        update: dict = {
            "feasibility": feasibility,
            "events": events,
        }
        if errors:
            update["errors"] = errors
        return update

    return feasibility_probe
