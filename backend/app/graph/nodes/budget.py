"""Budget check (pure deterministic math) and budget optimizer (LLM advice) nodes."""

from collections.abc import Callable

from app.graph.nodes.events_helper import make_event
from app.graph.state import TripState
from app.llm.client import LLMClient
from app.services.budget_math import compute_budget_report
from app.services.itinerary_sequencer import sequence_itinerary
from app.services.money import format_money


def budget_check(state: TripState) -> dict:
    """Deterministic fan-in barrier computing exact totals and budget compliance."""
    request = state["request"]
    allocation = state["allocation"]
    assert request is not None and allocation is not None

    flight_res = state.get("flight_result")
    stay_res = state.get("stay_result")
    activity_res = state.get("activity_result")

    flights_minor = flight_res.selected_cost_minor if flight_res else 0
    stay_minor = stay_res.selected_cost_minor if stay_res else 0
    dropped_ids: list[str] = []
    reconciled_activity = activity_res
    if activity_res is not None:
        selected_ids = activity_res.selected_ids or [
            item.candidate_id for day in activity_res.day_plans for item in day.items
        ]
        candidates_by_id = {candidate.id: candidate for candidate in activity_res.candidates}
        selected_candidates = [
            candidates_by_id[candidate_id]
            for candidate_id in selected_ids
            if candidate_id in candidates_by_id
        ]
        flight = next(
            (candidate for candidate in flight_res.candidates if candidate.id == flight_res.selected_id),
            None,
        ) if flight_res else None
        stay = next(
            (candidate for candidate in stay_res.candidates if candidate.id == stay_res.selected_id),
            None,
        ) if stay_res else None
        final_day_plans = sequence_itinerary(
            request,
            selected_candidates,
            stay,
            flight,
            available_activities=activity_res.candidates,
        )
        surviving_ids = [item.candidate_id for day in final_day_plans for item in day.items]
        dropped_ids = [candidate_id for candidate_id in selected_ids if candidate_id not in set(surviving_ids)]
        activities_minor = sum(item.cost_minor for day in final_day_plans for item in day.items)
        reconciled_activity = activity_res.model_copy(
            update={
                "selected_ids": surviving_ids,
                "day_plans": final_day_plans,
                "total_cost_minor": activities_minor,
            }
        )
    else:
        activities_minor = 0

    report = compute_budget_report(
        request,
        allocation,
        flights_minor=flights_minor,
        stay_minor=stay_minor,
        activities_minor=activities_minor,
        daily_living_minor=allocation.daily_living_floor_minor,
    )

    event = make_event(
        state,
        agent="budget",
        event_type="budget_checked",
        message=(
            f"Budget check: total={format_money(report.total_minor, request.currency)} "
            f"vs budget={format_money(report.budget_minor, request.currency)} "
            f"({'within budget' if report.within_budget else 'overrun ' + format_money(report.overrun_minor, request.currency)})."
        ),
        payload={
            "currency": request.currency,
            "total_minor": report.total_minor,
            "budget_minor": report.budget_minor,
            "overrun_minor": report.overrun_minor,
            "remaining_minor": report.remaining_minor,
            "within_budget": report.within_budget,
            "flights_minor": report.flights_minor,
            "stay_minor": report.stay_minor,
            "activities_minor": report.activities_minor,
            "daily_living_minor": report.daily_living_minor,
            "allocation": allocation.model_dump(),
        },
    )
    retry_counts = dict(state.get("retry_counts", {}))
    pending_retries: list[str] = []
    node_category = {
        "flight_agent": "flights",
        "accommodation_agent": "stay",
        "activity_agent": "activities",
    }
    for error in state.get("errors", []):
        category = node_category.get(error.node)
        if category and error.retryable and retry_counts.get(category, 0) < 1:
            retry_counts[category] = retry_counts.get(category, 0) + 1
            pending_retries.append(category)

    events = [event]
    if dropped_ids:
        dropped_names = [
            candidate.name
            for candidate in activity_res.candidates
            if candidate.id in dropped_ids
        ]
        events.append(
            make_event(
                state,
                agent="activity",
                event_type="agent_progress",
                offset=1,
                message=(
                    "Activities could not be scheduled and were removed from the cost: "
                    + ", ".join(dropped_names)
                ),
                payload={
                    "debug": True,
                    "dropped_ids": dropped_ids,
                    "dropped_names": dropped_names,
                },
            )
        )

    return {
        "activity_result": reconciled_activity,
        "budget_report": report,
        "retry_counts": retry_counts,
        "pending_retries": list(dict.fromkeys(pending_retries)),
        "events": events,
    }


def make_budget_optimizer_node(llm: LLMClient) -> Callable[[TripState], dict]:
    """Build the budget_optimizer node that requests trade-off advice from the LLM."""

    def budget_optimizer(state: TripState) -> dict:
        request = state["request"]
        report = state["budget_report"]
        allocation = state["allocation"]
        feasibility = state["feasibility"]
        assert (
            request is not None
            and report is not None
            and allocation is not None
            and feasibility is not None
        )

        next_rev = state.get("revision_count", 0) + 1
        advice = llm.advise_budget_revision(
            request,
            report,
            allocation,
            feasibility,
            revision_no=next_rev,
        )
        event = make_event(
            state,
            agent="budget",
            event_type="agent_progress",
            message=(
                f"Optimizer proposed {len(advice.suggestions)} adjustment(s) "
                f"to address overrun of {format_money(report.overrun_minor, request.currency)}."
            ),
            payload={
                "recommended_ceilings": advice.recommended_ceilings.model_dump(),
            },
        )
        return {
            "optimizer_advice": advice,
            "events": [event],
        }

    return budget_optimizer
