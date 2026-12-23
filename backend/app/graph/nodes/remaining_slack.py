"""One bounded activity pass that spends only verified remaining trip slack."""

from collections.abc import Callable

from app.graph.nodes.events_helper import make_event
from app.graph.state import TripState
from app.llm.client import LLMClient
from app.llm.errors import LLMError
from app.schemas.plan import ActivityResult, CategoryAllocation
from app.services.budget_math import compute_budget_report
from app.services.itinerary_sequencer import sequence_itinerary
from app.services.money import format_money


def make_remaining_slack_node(llm: LLMClient) -> Callable[[TripState], dict]:
    """Build a node that attempts one candidate-ID-only activity enrichment pass."""

    def use_remaining_slack(state: TripState) -> dict:
        request = state["request"]
        allocation = state["allocation"]
        report = state.get("budget_report")
        current = state.get("activity_result")
        assert request is not None and allocation is not None and report is not None

        started = make_event(
            state,
            agent="budget",
            event_type="agent_started",
            message=(
                "Checking for additional activities within remaining slack "
                f"{format_money(report.remaining_minor, request.currency)}."
            ),
            payload={"remaining_minor": report.remaining_minor},
        )
        if current is None or not current.candidates or report.remaining_minor <= 0:
            return {
                "slack_pass_done": True,
                "events": [started],
            }

        existing_ids = current.selected_ids or [
            item.candidate_id for day in current.day_plans for item in day.items
        ]
        existing_id_set = set(existing_ids)
        remaining_candidates = [
            candidate for candidate in current.candidates if candidate.id not in existing_id_set
        ]
        if not remaining_candidates:
            return {
                "slack_pass_done": True,
                "events": [
                    started,
                    make_event(
                        state,
                        agent="budget",
                        event_type="agent_completed",
                        offset=1,
                        message="No unselected activities remain for the slack pass.",
                    ),
                ],
            }

        try:
            selection = llm.curate_activities(
                request,
                remaining_candidates,
                ceiling_minor=report.remaining_minor,
                avoid_ids=existing_ids,
            )
        except LLMError as exc:
            warning = "Remaining-slack activity pass skipped because the activity service failed."
            return {
                "slack_pass_done": True,
                "slack_pass_warning": warning,
                "events": [
                    started,
                    make_event(
                        state,
                        agent="budget",
                        event_type="warning",
                        offset=1,
                        message=warning,
                        payload={"code": exc.code},
                    ),
                ],
            }

        by_id = {candidate.id: candidate for candidate in remaining_candidates}
        added_ids = selection.selected_ids
        if len(added_ids) != len(set(added_ids)) or any(cid not in by_id for cid in added_ids):
            warning = "Remaining-slack activity pass returned invalid candidate IDs; kept the prior plan."
            return {
                "slack_pass_done": True,
                "slack_pass_warning": warning,
                "events": [
                    started,
                    make_event(
                        state,
                        agent="budget",
                        event_type="warning",
                        offset=1,
                        message=warning,
                    ),
                ],
            }

        existing_by_id = {candidate.id: candidate for candidate in current.candidates}
        all_selected_ids = existing_ids + added_ids
        selected = [existing_by_id[cid] for cid in all_selected_ids]
        flight_result = state.get("flight_result")
        stay_result = state.get("stay_result")
        flight = next(
            (candidate for candidate in flight_result.candidates if candidate.id == flight_result.selected_id),
            None,
        ) if flight_result else None
        stay = next(
            (candidate for candidate in stay_result.candidates if candidate.id == stay_result.selected_id),
            None,
        ) if stay_result else None
        day_plans = sequence_itinerary(
            request,
            selected,
            stay,
            flight,
            available_activities=current.candidates,
        )
        surviving_ids = [item.candidate_id for day in day_plans for item in day.items]
        surviving_id_set = set(surviving_ids)
        dropped_ids = [candidate_id for candidate_id in all_selected_ids if candidate_id not in surviving_id_set]
        new_activity_total = sum(item.cost_minor for day in day_plans for item in day.items)
        verified_report = compute_budget_report(
            request,
            allocation,
            flights_minor=flight_result.selected_cost_minor if flight_result else 0,
            stay_minor=stay_result.selected_cost_minor if stay_result else 0,
            activities_minor=new_activity_total,
            daily_living_minor=report.daily_living_minor,
        )
        if not verified_report.within_budget:
            warning = "Remaining-slack activity pass exceeded the trip budget; kept the prior plan."
            return {
                "slack_pass_done": True,
                "slack_pass_warning": warning,
                "events": [
                    started,
                    make_event(
                        state,
                        agent="budget",
                        event_type="warning",
                        offset=1,
                        message=warning,
                        payload={"reverted": True},
                    ),
                ],
            }

        dropped_id_set = set(dropped_ids)
        dropped_names = [candidate.name for candidate in selected if candidate.id in dropped_id_set]
        if dropped_ids:
            warning = "Remaining-slack sequencing dropped activities: " + ", ".join(dropped_names)
        else:
            warning = None
        updated = ActivityResult(
            candidates=current.candidates,
            selected_ids=surviving_ids,
            day_plans=day_plans,
            total_cost_minor=new_activity_total,
            status="ok",
            rationale=(
                f"{current.rationale} Added {len(added_ids)} activities from remaining slack."
            ),
        )
        # The run is completed after this bounded pass. Tighten ceilings to
        # realized spend so category slack cannot become negative after enrichment.
        allocation = CategoryAllocation(
            flights_minor=flight_result.selected_cost_minor if flight_result else 0,
            stay_minor=stay_result.selected_cost_minor if stay_result else 0,
            activities_minor=new_activity_total,
            daily_living_floor_minor=allocation.daily_living_floor_minor,
        )
        event = make_event(
            state,
            agent="budget",
            event_type="agent_completed",
            offset=1,
            message=(
                f"Remaining-slack pass added {len(added_ids)} activities; "
                f"new activity total is {format_money(new_activity_total, request.currency)}."
            ),
            payload={
                "added_ids": added_ids,
                "activities_minor": new_activity_total,
                "total_minor": verified_report.total_minor,
                "remaining_minor": verified_report.remaining_minor,
            },
        )
        return {
            "activity_result": updated,
            "allocation": allocation,
            "slack_pass_done": True,
            # Sequencing details are useful for debugging but are not user-facing
            # warnings; actual budget and LLM failures above remain visible.
            "slack_pass_warning": None,
            "events": [
                started,
                event,
                *(
                    [
                        make_event(
                            state,
                            agent="activity",
                            event_type="agent_progress",
                            offset=2,
                            message=warning,
                            payload={
                                "debug": True,
                                "dropped_ids": dropped_ids,
                                "dropped_names": dropped_names,
                            },
                        )
                    ]
                    if warning
                    else []
                ),
            ],
        }

    return use_remaining_slack
