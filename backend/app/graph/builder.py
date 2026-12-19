"""LangGraph StateGraph assembly for Atlas Crew AI."""

from collections.abc import Callable
from datetime import date

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Send

from app.graph.nodes.activity_agent import make_activity_agent_node
from app.graph.nodes.budget import budget_check, make_budget_optimizer_node
from app.graph.nodes.feasibility_probe import make_feasibility_probe_node
from app.graph.nodes.flight_agent import make_flight_agent_node
from app.graph.nodes.manager import (
    finalize_infeasible,
    make_manager_finalize_node,
    make_manager_plan_node,
    manager_revise,
)
from app.graph.nodes.remaining_slack import make_remaining_slack_node
from app.graph.nodes.stay_agent import make_stay_agent_node
from app.graph.nodes.validate_input import make_validate_input_node
from app.graph.state import TripState
from app.llm.client import LLMClient
from app.providers.registry import ProviderBundle
from app.schemas.plan import CategoryName

CATEGORY_TO_NODE: dict[CategoryName, str] = {
    "flights": "flight_agent",
    "stay": "accommodation_agent",
    "activities": "activity_agent",
}


def build_trip_graph(
    *,
    providers: ProviderBundle,
    llm: LLMClient,
    max_revisions: int = 3,
    activity_slack_threshold_minor: int = 5000,
    clock: Callable[[], date] = date.today,
) -> CompiledStateGraph:
    """
    Build and compile the cyclic multi-agent LangGraph state machine.

    Fan-in note (LangGraph 1.3): `budget_check` is registered with `defer=True`
    so it acts as a barrier across whatever worker subset ran in the active
    superstep—all 3 workers on `manager_plan` fan-out, and 1..3 targeted workers
    dispatched via `Send` on `manager_revise` re-runs.
    """
    builder = StateGraph(TripState)

    builder.add_node("validate_input", make_validate_input_node(clock=clock))
    builder.add_node("feasibility_probe", make_feasibility_probe_node(providers))
    builder.add_node("finalize_infeasible", finalize_infeasible)
    builder.add_node("manager_plan", make_manager_plan_node(llm))
    builder.add_node("flight_agent", make_flight_agent_node(providers, llm))
    builder.add_node("accommodation_agent", make_stay_agent_node(providers, llm))
    builder.add_node("activity_agent", make_activity_agent_node(providers, llm))
    builder.add_node("budget_check", budget_check, defer=True)
    builder.add_node("budget_optimizer", make_budget_optimizer_node(llm))
    builder.add_node("use_remaining_slack", make_remaining_slack_node(llm))
    builder.add_node("manager_revise", manager_revise)
    builder.add_node("manager_finalize", make_manager_finalize_node(llm))

    builder.add_edge(START, "validate_input")
    builder.add_edge("validate_input", "feasibility_probe")

    def route_after_feasibility(state: TripState) -> str:
        feas = state.get("feasibility")
        if feas is not None and not feas.feasible:
            return "finalize_infeasible"
        return "manager_plan"

    builder.add_conditional_edges(
        "feasibility_probe",
        route_after_feasibility,
        {
            "finalize_infeasible": "finalize_infeasible",
            "manager_plan": "manager_plan",
        },
    )

    # Parallel fan-out from manager_plan to all 3 specialist workers.
    builder.add_edge("manager_plan", "flight_agent")
    builder.add_edge("manager_plan", "accommodation_agent")
    builder.add_edge("manager_plan", "activity_agent")

    # All 3 workers converge onto deferred budget_check.
    builder.add_edge("flight_agent", "budget_check")
    builder.add_edge("accommodation_agent", "budget_check")
    builder.add_edge("activity_agent", "budget_check")

    def route_after_budget_check(state: TripState) -> list[Send] | str:
        pending_retries = state.get("pending_retries", [])
        if pending_retries:
            worker_state = dict(state)
            return [
                Send(CATEGORY_TO_NODE[category], worker_state)
                for category in pending_retries
            ]

        retry_succeeded = set(state.get("retry_succeeded", []))
        succeeded_nodes = {
            "flights": "flight_agent",
            "stay": "accommodation_agent",
            "activities": "activity_agent",
        }
        succeeded_node_names = {
            succeeded_nodes[category]
            for category in retry_succeeded
        }
        errors = [
            error
            for error in state.get("errors", [])
            if error.node not in succeeded_node_names
        ]
        worker_statuses = [
            res.status
            for res in (
                state.get("flight_result"),
                state.get("stay_result"),
                state.get("activity_result"),
            )
            if res is not None
        ]
        if errors or any(s in ("error", "no_results") for s in worker_statuses):
            return "manager_finalize"

        report = state.get("budget_report")
        if report is not None and report.within_budget:
            if (
                not state.get("slack_pass_done", False)
                and report.remaining_minor > activity_slack_threshold_minor
            ):
                return "use_remaining_slack"
            return "manager_finalize"

        if state.get("revision_count", 0) < max_revisions:
            return "budget_optimizer"
        return "manager_finalize"

    builder.add_conditional_edges(
        "budget_check",
        route_after_budget_check,
        [
            "flight_agent",
            "accommodation_agent",
            "activity_agent",
            "manager_finalize",
            "budget_optimizer",
            "use_remaining_slack",
        ],
    )

    builder.add_edge("use_remaining_slack", "budget_check")

    builder.add_edge("budget_optimizer", "manager_revise")

    def route_revisions(state: TripState) -> list[Send] | str:
        instructions = state.get("pending_instructions", [])
        if not instructions:
            return "manager_finalize"
        worker_state = dict(state)
        return [
            Send(CATEGORY_TO_NODE[inst.category], worker_state)
            for inst in instructions
        ]

    builder.add_conditional_edges(
        "manager_revise",
        route_revisions,
        [
            "flight_agent",
            "accommodation_agent",
            "activity_agent",
            "manager_finalize",
        ],
    )

    builder.add_edge("manager_finalize", END)
    builder.add_edge("finalize_infeasible", END)

    return builder.compile()
