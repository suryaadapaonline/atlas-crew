"""Manager supervisor nodes: plan, revise (with deterministic guard), and finalize."""

from collections.abc import Callable
from datetime import UTC, datetime

from app.graph.nodes.events_helper import make_event
from app.graph.state import TripState
from app.llm.client import LLMClient
from app.llm.errors import LLMError
from app.llm.fake import build_template_summary
from app.schemas.candidates import ActivityCandidate, FlightCandidate, StayCandidate
from app.schemas.plan import (
    CategoryName,
    FinalPlan,
    RevisionRecord,
    TripStatus,
)
from app.services.budget_math import (
    compute_initial_allocation,
    validate_or_rebalance_ceilings,
)
from app.services.itinerary_sequencer import minimum_activity_counts, sequence_itinerary
from app.services.money import format_money
from app.services.narrative_guard import guard_narrative_summary


def make_manager_plan_node(llm: LLMClient) -> Callable[[TripState], dict]:
    """Compute initial category ceilings, optionally using LLM-proposed ratios."""

    def manager_plan(state: TripState) -> dict:
        request = state["request"]
        feasibility = state["feasibility"]
        assert request is not None and feasibility is not None

        proposed_weights = None
        try:
            weights = llm.propose_allocation_weights(request, feasibility)
            proposed_weights = (
                weights.flights_pct,
                weights.stay_pct,
                weights.activities_pct,
            )
        except LLMError:
            proposed_weights = None

        allocation = compute_initial_allocation(
            request.budget_minor,
            feasibility,
            request.nights,
            priority_category=request.preferences.priority_category,
            proposed_weights=proposed_weights,
        )
        event = make_event(
            state,
            agent="manager",
            event_type="agent_completed",
            message=(
                f"Allocated initial ceilings: flights={format_money(allocation.flights_minor, request.currency)}, "
                f"stay={format_money(allocation.stay_minor, request.currency)}, "
                f"activities={format_money(allocation.activities_minor, request.currency)}, "
                f"living_reserve={format_money(allocation.daily_living_floor_minor, request.currency)}."
            ),
            payload=allocation.model_dump(),
        )
        return {
            "allocation": allocation,
            "events": [event],
        }

    return manager_plan


def manager_revise(state: TripState) -> dict:
    """
    Validate optimizer advice deterministically, update ceilings, and emit targeted instructions.

    This is the ONLY node permitted to increment `revision_count`.
    """
    request = state["request"]
    report = state["budget_report"]
    allocation = state["allocation"]
    feasibility = state["feasibility"]
    advice = state.get("optimizer_advice")
    assert (
        request is not None
        and report is not None
        and allocation is not None
        and feasibility is not None
    )

    avoid_map: dict[CategoryName, list[str]] = {}
    flight_res = state.get("flight_result")
    if flight_res and flight_res.selected_id:
        avoid_map["flights"] = [flight_res.selected_id]
    stay_res = state.get("stay_result")
    if stay_res and stay_res.selected_id:
        avoid_map["stay"] = [stay_res.selected_id]

    new_alloc, instructions, used_fallback = validate_or_rebalance_ceilings(
        advice,
        report,
        allocation,
        feasibility,
        priority_category=request.preferences.priority_category,
        avoid_ids_by_category=avoid_map,
    )

    next_rev = state.get("revision_count", 0) + 1
    targeted_categories = [inst.category for inst in instructions]
    record = RevisionRecord(
        revision_no=next_rev,
        total_before_minor=report.total_minor,
        total_after_minor=None,
        targeted_categories=targeted_categories,
        instructions=instructions,
        used_fallback_rule=used_fallback,
        timestamp=datetime.now(UTC),
    )

    event = make_event(
        state,
        agent="manager",
        event_type="revision_issued",
        message=(
            f"Revision #{next_rev}: targeting {targeted_categories or ['none']} "
            f"(before={format_money(report.total_minor, request.currency)}, "
            f"fallback={used_fallback})."
        ),
        payload={
            "revision_no": next_rev,
            "targeted_categories": targeted_categories,
            "new_allocation": new_alloc.model_dump(),
            "used_fallback_rule": used_fallback,
        },
    )

    return {
        "allocation": new_alloc,
        "pending_instructions": instructions,
        "revision_count": next_rev,
        "revision_history": [record],
        "events": [event],
    }


def _selected_flight(state: TripState) -> FlightCandidate | None:
    res = state.get("flight_result")
    if not res or not res.selected_id:
        return None
    for cand in res.candidates:
        if cand.id == res.selected_id:
            return cand
    return None


def _selected_stay(state: TripState) -> StayCandidate | None:
    res = state.get("stay_result")
    if not res or not res.selected_id:
        return None
    for cand in res.candidates:
        if cand.id == res.selected_id:
            return cand
    return None


def _selected_activities(state: TripState) -> list[ActivityCandidate]:
    res = state.get("activity_result")
    if not res or not res.day_plans:
        return []
    chosen_ids = [item.candidate_id for day in res.day_plans for item in day.items]
    by_id = {c.id: c for c in res.candidates}
    return [by_id[cid] for cid in chosen_ids if cid in by_id]


def make_manager_finalize_node(llm: LLMClient) -> Callable[[TripState], dict]:
    """Build the manager_finalize node that sequences the itinerary and summarizes."""

    def manager_finalize(state: TripState) -> dict:
        request = state["request"]
        report = state.get("budget_report")
        feasibility = state.get("feasibility")
        retry_succeeded = set(state.get("retry_succeeded", []))
        succeeded_nodes = {
            "flights": "flight_agent",
            "stay": "accommodation_agent",
            "activities": "activity_agent",
        }
        succeeded_node_names = {succeeded_nodes[category] for category in retry_succeeded}
        errors = [
            error
            for error in state.get("errors", [])
            if error.node not in succeeded_node_names
        ]
        revision_history = state.get("revision_history", [])
        assert request is not None

        flight_res = state.get("flight_result")
        stay_res = state.get("stay_result")
        activity_res = state.get("activity_result")

        worker_failed = any(
            res is not None and res.status in ("error", "no_results")
            for res in (flight_res, stay_res, activity_res)
        )

        status: TripStatus
        if errors or worker_failed:
            status = "degraded"
        elif report is not None and not report.within_budget:
            status = "over_budget"
        else:
            status = "completed"

        selected_flight = _selected_flight(state)
        selected_stay = _selected_stay(state)
        available_activities = activity_res.candidates if activity_res is not None else []
        # budget_check has already sequenced with selected flight/stay and
        # reconciled activity cost. Keep that exact itinerary for final output.
        day_plans = (
            activity_res.day_plans
            if activity_res is not None
            else sequence_itinerary(request, [], selected_stay, selected_flight)
        )

        warnings: list[str] = [
            error.message
            if error.message.startswith("daily quota exhausted for model ")
            else "Planning service failed; the plan may be incomplete."
            for error in errors
        ]
        previous_warning_messages = [
            event.message
            for event in state.get("events", [])
            if event.event_type == "warning"
        ]
        warnings.extend(previous_warning_messages)
        suggestions: list[str] = []
        activity_minima = minimum_activity_counts(
            request,
            available_activities,
            selected_flight,
        )
        minimum_warnings: list[str] = []
        for day_index, required_count in activity_minima.items():
            scheduled_count = len(day_plans[day_index - 1].items)
            if scheduled_count < required_count:
                minimum_warnings.append(
                    f"Activity minimum not met on Day {day_index}: scheduled {scheduled_count} of "
                    f"{required_count}; budget, candidate availability, or timing limited the plan."
                )
        warnings.extend(minimum_warnings)
        if state.get("slack_pass_warning"):
            warnings.append(state["slack_pass_warning"])
        if status == "over_budget" and report is not None:
            gap = format_money(report.overrun_minor, request.currency)
            warnings.append(f"Plan exceeds budget by {gap} after {state.get('revision_count', 0)} revision(s).")
            suggestions.append(f"Increase budget by {gap} or shorten stay / adjust dates.")
        warnings = list(dict.fromkeys(warnings))

        fallback_summary = build_template_summary(
            request=request,
            status=status,
            selected_flight=selected_flight,
            selected_stay=selected_stay,
            budget_report=report,
            revision_history=revision_history,
        )
        try:
            llm_summary = llm.summarize_plan(
                request,
                status,
                selected_flight,
                selected_stay,
                report,
                revision_history,
            )
        except LLMError:
            llm_summary = fallback_summary

        summary, _ = guard_narrative_summary(
            llm_summary,
            currency=request.currency,
            budget_minor=request.budget_minor,
            budget_report=report,
            fallback_summary=fallback_summary,
        )

        totals_by_rev = {
            ev.revision_no: ev.payload["total_minor"]
            for ev in state.get("events", [])
            if ev.event_type == "budget_checked" and "total_minor" in ev.payload
        }
        enriched_history = [
            rec.model_copy(update={"total_after_minor": totals_by_rev.get(rec.revision_no)})
            for rec in revision_history
        ]

        final_plan = FinalPlan(
            trip_id=state.get("trip_id", "unknown"),
            status=status,
            currency=request.currency,
            summary=summary,
            selected_flight=selected_flight,
            selected_stay=selected_stay,
            day_plans=day_plans,
            budget_report=report,
            feasibility=feasibility,
            revision_count=state.get("revision_count", 0),
            revision_history=enriched_history,
            warnings=warnings,
            suggestions=suggestions,
        )

        final_warning_events = [
            make_event(
                state,
                agent="manager",
                event_type="warning",
                offset=offset,
                message=warning,
            )
            for offset, warning in enumerate(warnings)
            if warning not in previous_warning_messages
        ]
        events = [
            *final_warning_events,
            make_event(
                state,
                agent="manager",
                event_type="plan_ready",
                offset=len(final_warning_events),
                message=f"Final plan ready with status={status}.",
                payload={"status": status},
            ),
            make_event(
                state,
                agent="system",
                event_type="done",
                offset=len(final_warning_events) + 1,
                message="Orchestration finished.",
                payload={"status": status},
            ),
        ]

        return {
            "status": status,
            "final_plan": final_plan,
            "events": events,
        }

    return manager_finalize


def finalize_infeasible(state: TripState) -> dict:
    """Early-exit finalizer when pre-LLM feasibility probe detects floor > budget."""
    request = state["request"]
    feasibility = state["feasibility"]
    assert request is not None and feasibility is not None

    shortfall = format_money(feasibility.shortfall_minor, request.currency)
    floor_str = format_money(feasibility.floor_cost_minor, request.currency)
    budget_str = format_money(request.budget_minor, request.currency)

    summary = (
        f"Trip {request.origin} -> {request.destination} ({request.nights} night(s)) "
        f"is infeasible under budget {budget_str}: minimum floor is {floor_str} "
        f"(shortfall {shortfall})."
    )
    warning = f"Budget shortfall of {shortfall} below minimum viable floor."
    final_plan = FinalPlan(
        trip_id=state.get("trip_id", "unknown"),
        status="infeasible",
        currency=request.currency,
        summary=summary,
        feasibility=feasibility,
        revision_count=0,
        warnings=[warning],
        suggestions=feasibility.suggestions,
    )
    events = [
        make_event(
            state,
            agent="manager",
            event_type="warning",
            offset=0,
            message=warning,
        ),
        make_event(
            state,
            agent="manager",
            event_type="plan_ready",
            offset=1,
            message=summary,
            payload={"status": "infeasible", "shortfall_minor": feasibility.shortfall_minor},
        ),
        make_event(
            state,
            agent="system",
            event_type="done",
            offset=2,
            message="Orchestration finished early (infeasible budget).",
            payload={"status": "infeasible"},
        ),
    ]
    return {
        "status": "infeasible",
        "final_plan": final_plan,
        "events": events,
    }
