#!/usr/bin/env python3
"""Live Gemini smoke run: comfortable, tight, and impossible budgets."""

from __future__ import annotations

import argparse
import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_ROOT = REPO_ROOT / "backend"
sys.path.insert(0, str(BACKEND_ROOT))

from app.config import get_settings
from app.graph.builder import build_trip_graph
from app.llm.gemini import GeminiClient
from app.providers.mock.adapters import (
    MockFlightProvider,
    MockPlacesProvider,
    MockStayProvider,
)
from app.providers.registry import ProviderBundle
from app.schemas.trip_request import TripPreferences, TripRequest
from app.services.money import major_to_minor


def main() -> int:
    parser = argparse.ArgumentParser(description="Run selected live Gemini trip scenarios.")
    parser.add_argument("--model", help="Override both configured Gemini model tiers for this run.")
    parser.add_argument(
        "--only",
        choices=("comfortable", "tight", "impossible"),
        help="Run only the named budget scenario.",
    )
    args = parser.parse_args()
    settings = get_settings()
    if args.model:
        settings = settings.model_copy(
            update={"llm_fast_model": args.model, "llm_manager_model": args.model}
        )
    print(f"Model: {settings.llm_fast_model}")
    total_calls = 0
    if not settings.gemini_api_key.get_secret_value():
        print("FAIL: GEMINI_API_KEY is not set")
        print(f"Total LLM calls used: {total_calls}")
        return 1

    providers = ProviderBundle(
        flights=MockFlightProvider(),
        stays=MockStayProvider(),
        places=MockPlacesProvider(),
    )
    start = date.today() + timedelta(days=30)

    scenarios = [
        ("comfortable", 100000),
        ("tight", 30000),
        ("impossible", 5000),
    ]
    if args.only:
        scenarios = [scenario for scenario in scenarios if scenario[0] == args.only]

    for name, budget_major in scenarios:
        llm = GeminiClient(settings)
        request = TripRequest.model_validate(
            {
                "origin": "Bengaluru",
                "destination": "Goa",
                "start_date": start.isoformat(),
                "end_date": (start + timedelta(days=4)).isoformat(),
                "travelers": 1,
                "budget_minor": major_to_minor(Decimal(budget_major), "INR"),
                "currency": "INR",
                "preferences": TripPreferences(
                    pace="balanced",
                    interests=["culture", "food"],
                ).model_dump(),
            },
            context={"today": date.today()},
        )
        valid_ids = {
            c.id
            for c in providers.flights.search_flights(request, allow_layovers=True)
        }
        valid_ids.update(c.id for c in providers.stays.search_stays(request, widen_area=True))
        valid_ids.update(c.id for c in providers.places.search_activities(request))

        graph = build_trip_graph(providers=providers, llm=llm, max_revisions=settings.max_revisions)
        initial = {
            "trip_id": f"smoke-{name}",
            "user_id": "smoke-user",
            "request": request,
            "revision_history": [],
            "events": [],
            "errors": [],
            "retry_counts": {},
            "pending_retries": [],
            "retry_succeeded": [],
        }
        final = None
        state_errors = []
        for update in graph.stream(initial, stream_mode="updates"):
            for node_output in update.values():
                if isinstance(node_output, dict):
                    state_errors.extend(node_output.get("errors", []))
                    if node_output.get("final_plan") is not None:
                        final = node_output["final_plan"]
        total_calls += llm.get_call_count()

        if final is None:
            print(f"FAIL {name}: graph returned no final plan")
            continue

        selected_ids = set()
        if final.selected_flight:
            selected_ids.add(final.selected_flight.id)
        if final.selected_stay:
            selected_ids.add(final.selected_stay.id)
        for day in final.day_plans:
            selected_ids.update(item.candidate_id for item in day.items)

        all_ids_valid = selected_ids <= valid_ids
        metrics = llm.get_metrics()
        tokens = sum(metric.tokens_in + metric.tokens_out for metric in metrics)
        print(
            f"{name}: status={final.status} total={final.budget_report.total_minor if final.budget_report else 0} "
            f"revisions={final.revision_count} tokens={tokens} all_ids_valid={all_ids_valid} metrics_calls={len(metrics)}"
        )
        for error in state_errors:
            print(
                f"  error: node={error.node} code={error.code} "
                f"message={error.message} retryable={error.retryable}"
            )

    print(f"Total LLM calls used: {total_calls}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
