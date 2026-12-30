"""Independent oracle and graph robustness regression coverage."""

import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import pytest
from evals.oracle import living_reserve, minimum_total, scheduler, solve
from evals.robustness import SlowFlightLLM, fault_bundle
from evals.run import execute, metrics
from evals.scenarios import TODAY, generate, providers

from app.schemas.trip_request import TripRequest
from app.services.itinerary_sequencer import sequence_itinerary


def test_oracle_enumerates_small_catalog_without_app_probe_or_sequencer(monkeypatch):
    scenario = generate(4)[3]
    request = TripRequest.model_validate(scenario["request"], context={"today": TODAY})
    bundle = providers()
    flight = bundle.flights.search_flights(request)[0]
    stay = bundle.stays.search_stays(request, widen_area=True)[0]
    source = bundle.places.search_activities(request)[0]
    activities = [
        source.model_copy(
            update={
                "id": str(i),
                "price_minor": price,
                "best_time_of_day": "morning",
                "duration_minutes": 30,
            }
        )
        for i, price in enumerate((0, 10, 20))
    ]
    tiny = SimpleNamespace(
        flights=SimpleNamespace(search_flights=lambda *a, **k: [flight]),
        stays=SimpleNamespace(search_stays=lambda *a, **k: [stay]),
        places=SimpleNamespace(search_activities=lambda *a, **k: activities),
    )

    def forbidden(*args, **kwargs):
        raise AssertionError("Oracle must be independent")

    monkeypatch.setattr("app.services.budget_math.evaluate_feasibility", forbidden)
    monkeypatch.setattr("app.services.itinerary_sequencer.sequence_itinerary", forbidden)
    floor = flight.price_minor + stay.total_price_minor + living_reserve(request)
    assert minimum_total(request, tiny) == floor
    request = request.model_copy(update={"budget_minor": floor + 25})
    result = solve(request, tiny)
    assert result["best_total"] == floor + 20
    assert result["best_activity_count"] == 2
    assert result["unavoidable_reason"] == "catalog_size"


def test_exact_day_search_tries_alternative_order_and_proves_shortage():
    fit, targets = scheduler((("evening", 90), ("morning", 90)), ((540, 1350),), "relaxed")
    assert fit(3) == (3,)
    fit, targets = scheduler((("evening", 90),), ((540, 1350),) * 3, "relaxed")
    assert fit(1, minimum=True) is None
    assert sum(targets) == 4


def test_sequencer_fills_full_day_before_proximity_to_late_activity():
    request = TripRequest.model_validate(generate(4)[3]["request"], context={"today": TODAY})
    source = providers().places.search_activities(request)[0]
    candidates = [
        source.model_copy(
            update={"id": str(i), "best_time_of_day": slot, "duration_minutes": duration}
        )
        for i, (slot, duration) in enumerate(
            [
                ("evening", 180),
                ("evening", 180),
                ("morning", 90),
                ("morning", 90),
                ("afternoon", 90),
            ]
        )
    ]
    days = sequence_itinerary(request, candidates, None, None)
    assert len(days[1].items) >= 2


def test_minimum_metric_excludes_oracle_proven_unavoidable_plans():
    row, _ = execute(generate(4)[3])
    unavoidable = {
        **row,
        "oracle": {"min_fill_total": row["budget"] + 1},
        "violations": ["full_day_minimum"],
    }
    avoidable = {
        **row,
        "oracle": {"min_fill_total": row["budget"]},
        "violations": ["full_day_minimum"],
    }
    fulfilled = {**row, "oracle": {"min_fill_total": row["budget"]}, "violations": []}
    measured = metrics([unavoidable, avoidable, fulfilled])
    assert measured["oracle_quality_feasible_count"] == 2
    assert measured["avoidable_minimum_pass"] == 0.5


@pytest.mark.parametrize("mode", ["timeout", "rate_limit"])
@pytest.mark.parametrize("transient", [True, False])
def test_three_workers_recover_together_without_concurrent_state_writes(mode, transient):
    result, _ = execute(generate(4)[3], fault_bundle(providers(), mode, transient))
    assert result["exception"] is None
    assert result["status"] == ("completed" if transient else "degraded")
    assert result["retry_counts"] == {"flights": 1, "stay": 1, "activities": 1}


@pytest.mark.parametrize(
    ("delay", "status", "revisions"),
    [(2, "completed", 2), (3, "completed", 3), (99, "over_budget", 3)],
)
def test_explicit_scripted_revision_depth_exercises_real_graph(delay, status, revisions):
    result, _ = execute(generate(7)[6], llm=SlowFlightLLM(delay))
    assert result["status"] == status
    assert result["revisions"] == revisions
