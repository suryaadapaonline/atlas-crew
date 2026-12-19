"""CLI runner for Atlas Crew AI Milestone 2 (live graph stream + Mermaid export)."""

import argparse
import sys
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from app.config import get_settings
from app.graph.builder import build_trip_graph
from app.llm.fake import FakeLLM
from app.llm.gemini import GeminiClient
from app.providers.registry import get_providers
from app.schemas.plan import FinalPlan
from app.schemas.trip_request import CurrencyCode, TripPreferences, TripRequest
from app.services.money import format_money, major_to_minor


def _default_diagram_path() -> Path:
    repo_root = Path(__file__).resolve().parents[2]
    return repo_root / "docs" / "diagrams" / "trip_graph.mmd"


def _print_final_plan(plan: FinalPlan) -> None:
    cur = plan.currency
    print("\n" + "=" * 72)
    print(f"ATLAS CREW PLAN [{plan.status.upper()}]  |  Trip ID: {plan.trip_id}")
    print("=" * 72)
    print(plan.summary)

    if plan.revision_history:
        print("\n--- Negotiation Loop ---")
        for rec in plan.revision_history:
            before = format_money(rec.total_before_minor, cur)
            after = (
                format_money(rec.total_after_minor, cur)
                if rec.total_after_minor is not None
                else "pending"
            )
            targets = ", ".join(rec.targeted_categories) or "none"
            print(
                f"  Revision #{rec.revision_no}: {before} -> {after} "
                f"| targeted=[{targets}] | fallback={rec.used_fallback_rule}"
            )

    if plan.selected_flight is not None:
        flt = plan.selected_flight
        print("\n--- Flight ---")
        print(
            f"  {flt.airline} {flt.flight_number} ({flt.stops} stop(s), {flt.cabin_class}) "
            f"| Depart {flt.depart_at:%Y-%m-%d %H:%M} | Return {flt.return_at:%Y-%m-%d %H:%M} "
            f"| {format_money(flt.price_minor, cur)}"
        )

    if plan.selected_stay is not None:
        stay = plan.selected_stay
        print("\n--- Stay ---")
        print(
            f"  {stay.name} ({stay.stay_type}, {stay.rating}★) in {stay.neighborhood} "
            f"| {format_money(stay.nightly_rate_minor, cur)}/night "
            f"| Total: {format_money(stay.total_price_minor, cur)}"
        )

    if plan.day_plans:
        print("\n--- Day-Wise Itinerary ---")
        for day in plan.day_plans:
            print(
                f"  Day {day.day_index} ({day.date.isoformat()}) — {day.theme} "
                f"[{format_money(day.day_cost_minor, cur)}]"
            )
            if not day.items:
                print("    (Transit / free time)")
            for item in day.items:
                print(
                    f"    {item.start_time}-{item.end_time} [{item.slot}] "
                    f"{item.name} ({item.neighborhood}) — {format_money(item.cost_minor, cur)}"
                )

    if plan.budget_report is not None:
        rep = plan.budget_report
        print("\n--- Cost Breakdown ---")
        print(f"  Flights:            {format_money(rep.flights_minor, cur)}")
        print(f"  Stay:               {format_money(rep.stay_minor, cur)}")
        print(f"  Activities:         {format_money(rep.activities_minor, cur)}")
        print(f"  Daily Living Floor: {format_money(rep.daily_living_minor, cur)}")
        print("  ----------------------------------------")
        print(f"  Total:              {format_money(rep.total_minor, cur)}")
        print(f"  Budget:             {format_money(rep.budget_minor, cur)}")
        if rep.within_budget:
            print(f"  Remaining Slack:    {format_money(rep.remaining_minor, cur)}")
        else:
            print(f"  Overrun Gap:        {format_money(rep.overrun_minor, cur)}")

    if plan.warnings:
        print("\n--- Warnings ---")
        for warning in plan.warnings:
            print(f"  ! {warning}")

    if plan.suggestions:
        print("\n--- Suggestions ---")
        for suggestion in plan.suggestions:
            print(f"  * {suggestion}")


def _print_llm_usage(settings, llm: GeminiClient | FakeLLM) -> None:
    if isinstance(llm, GeminiClient):
        calls = llm.get_call_count()
    else:
        calls = len(llm.get_metrics())
    print(f"Total LLM calls: {calls}")


def run_trip_cli(args: argparse.Namespace) -> int:
    """Execute the multi-agent graph and stream live events to stdout."""
    base_settings = get_settings()
    settings = (
        base_settings.model_copy(update={"llm_mode": args.llm})
        if args.llm is not None
        else base_settings
    )
    providers = get_providers(settings)
    llm = GeminiClient(settings) if settings.llm_mode == "gemini" else FakeLLM()

    clock = (lambda: date.fromisoformat(args.today)) if args.today else date.today
    graph = build_trip_graph(
        providers=providers,
        llm=llm,
        max_revisions=settings.max_revisions,
        activity_slack_threshold_minor=settings.activity_slack_threshold_minor,
        clock=clock,
    )

    currency: CurrencyCode = args.currency
    budget_minor = major_to_minor(Decimal(args.budget), currency)
    interests = [item.strip() for item in args.interests.split(",") if item.strip()]

    request = TripRequest.model_validate(
        {
            "origin": args.origin,
            "destination": args.destination,
            "start_date": args.start,
            "end_date": args.end,
            "travelers": args.travelers,
            "budget_minor": budget_minor,
            "currency": currency,
            "preferences": TripPreferences(
                pace=args.pace,
                interests=interests or ["culture", "food"],
                stay_type=args.stay_type,
                priority_category=args.priority,
            ).model_dump(),
        },
        context={"today": clock()},
    )

    trip_id = f"cli-{uuid4().hex[:8]}"
    initial_state = {
        "trip_id": trip_id,
        "user_id": "cli-user",
        "request": request,
        "revision_history": [],
        "events": [],
        "errors": [],
    }

    print(f"Streaming Atlas Crew graph for trip {trip_id}...\n")
    if isinstance(llm, GeminiClient):
        print(
            f"LLM models: fast={settings.llm_fast_model}, "
            f"manager={settings.llm_manager_model}"
        )
    else:
        print("LLM model: fake-llm")
    final_plan: FinalPlan | None = None
    for update in graph.stream(initial_state, stream_mode="updates"):
        for node_name, node_output in update.items():
            if not isinstance(node_output, dict):
                continue
            for ev in node_output.get("events", []):
                print(
                    f"[rev={ev.revision_no}] [{node_name}/{ev.agent}] "
                    f"{ev.event_type}: {ev.message}",
                    flush=True,
                )
            if node_output.get("final_plan") is not None:
                final_plan = node_output["final_plan"]

    if final_plan is None:
        print("Error: Graph finished without producing a FinalPlan.", file=sys.stderr)
        _print_llm_usage(settings, llm)
        return 1

    _print_final_plan(final_plan)
    _print_llm_usage(settings, llm)
    return 0


def export_diagram_cli(args: argparse.Namespace) -> int:
    """Export the compiled LangGraph state machine as a Mermaid flowchart."""
    settings = get_settings()
    providers = get_providers(settings)
    graph = build_trip_graph(
        providers=providers,
        llm=FakeLLM(),
        max_revisions=settings.max_revisions,
        activity_slack_threshold_minor=settings.activity_slack_threshold_minor,
    )
    mermaid = graph.get_graph().draw_mermaid()
    out_path = Path(args.output) if args.output else _default_diagram_path()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(mermaid, encoding="utf-8")
    print(f"Exported Mermaid diagram to {out_path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.cli",
        description="Atlas Crew AI CLI runner and diagram exporter.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    run_cmd = sub.add_parser("run", help="Plan a trip and stream live multi-agent events.")
    run_cmd.add_argument("--origin", required=True)
    run_cmd.add_argument("--destination", required=True)
    run_cmd.add_argument("--start", required=True, help="Departure date YYYY-MM-DD")
    run_cmd.add_argument("--end", required=True, help="Return date YYYY-MM-DD")
    run_cmd.add_argument("--budget", required=True, help="Total budget in major currency units")
    run_cmd.add_argument(
        "--currency",
        default="INR",
        choices=["INR", "USD", "EUR", "GBP", "JPY"],
    )
    run_cmd.add_argument("--travelers", type=int, default=1)
    run_cmd.add_argument("--pace", default="balanced", choices=["relaxed", "balanced", "packed"])
    run_cmd.add_argument("--interests", default="culture,food")
    run_cmd.add_argument(
        "--stay-type",
        default="any",
        choices=["any", "hostel", "boutique", "hotel", "resort", "apartment"],
    )
    run_cmd.add_argument(
        "--priority",
        default=None,
        choices=["flights", "stay", "activities"],
    )
    run_cmd.add_argument("--today", default=None, help="Optional YYYY-MM-DD clock override")
    run_cmd.add_argument("--llm", choices=["fake", "gemini"], default=None)
    run_cmd.set_defaults(func=run_trip_cli)

    diag_cmd = sub.add_parser(
        "export-diagram",
        help="Export the compiled LangGraph diagram to docs/diagrams/trip_graph.mmd.",
    )
    diag_cmd.add_argument("--output", default=None)
    diag_cmd.set_defaults(func=export_diagram_cli)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
