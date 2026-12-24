"""End-to-end LangGraph state machine tests with mock providers and FakeLLM."""

import random
from datetime import date, datetime, time, timedelta

import pytest

from app.graph.builder import build_trip_graph
from app.graph.nodes.budget import budget_check
from app.llm.client import ActivitySelection, DayActivitySelection
from app.llm.errors import LLMRateLimitError
from app.llm.fake import FakeLLM
from app.providers.mock.adapters import (
    MockFlightProvider,
    MockPlacesProvider,
    MockStayProvider,
)
from app.providers.registry import ProviderBundle
from app.schemas.candidates import ActivityCandidate, FlightCandidate, StayCandidate
from app.schemas.plan import ActivityResult, CategoryAllocation, FlightResult
from app.schemas.trip_request import TripPreferences, TripRequest
from app.services.money import major_to_minor

FIXED_TODAY = date(2026, 6, 1)


def _clock() -> date:
    return FIXED_TODAY


def _make_request(
    *,
    budget_inr: int,
    origin: str = "Bengaluru",
    destination: str = "Goa",
    nights: int = 4,
    travelers: int = 1,
    priority: str | None = None,
) -> TripRequest:
    start = FIXED_TODAY + timedelta(days=20)
    return TripRequest.model_validate(
        {
            "origin": origin,
            "destination": destination,
            "start_date": start,
            "end_date": start + timedelta(days=nights),
            "travelers": travelers,
            "budget_minor": major_to_minor(budget_inr, "INR"),
            "currency": "INR",
            "preferences": TripPreferences(
                pace="balanced",
                interests=["culture", "food"],
                priority_category=priority,  # type: ignore[arg-type]
            ).model_dump(),
        },
        context={"today": FIXED_TODAY},
    )


def _initial_state(req: TripRequest, trip_id: str = "test-trip") -> dict:
    return {
        "trip_id": trip_id,
        "user_id": "test-user",
        "request": req,
        "revision_history": [],
        "events": [],
        "errors": [],
    }


def _mock_providers() -> ProviderBundle:
    return ProviderBundle(
        flights=MockFlightProvider(),
        stays=MockStayProvider(),
        places=MockPlacesProvider(),
    )


class CountingLLM(FakeLLM):
    """Spy wrapper around FakeLLM to count specialist & optimizer calls."""

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.flight_calls = 0
        self.stay_calls = 0
        self.activity_calls = 0
        self.optimizer_calls = 0

    def select_flight(
        self,
        request: TripRequest,
        candidates: list[FlightCandidate],
        ceiling_minor: int,
        avoid_ids: list[str] | None = None,
    ):
        self.flight_calls += 1
        return super().select_flight(request, candidates, ceiling_minor, avoid_ids=avoid_ids)

    def select_stay(
        self,
        request: TripRequest,
        candidates: list[StayCandidate],
        ceiling_minor: int,
        avoid_ids: list[str] | None = None,
    ):
        self.stay_calls += 1
        return super().select_stay(request, candidates, ceiling_minor, avoid_ids=avoid_ids)

    def curate_activities(
        self,
        request: TripRequest,
        candidates: list[ActivityCandidate],
        ceiling_minor: int,
        avoid_ids: list[str] | None = None,
    ):
        self.activity_calls += 1
        return super().curate_activities(request, candidates, ceiling_minor, avoid_ids=avoid_ids)

    def advise_budget_revision(self, request, report, allocation, feasibility, revision_no):
        self.optimizer_calls += 1
        return super().advise_budget_revision(
            request, report, allocation, feasibility, revision_no
        )


def test_happy_path_within_budget_zero_revisions() -> None:
    req = _make_request(budget_inr=90000)
    llm = CountingLLM()
    graph = build_trip_graph(providers=_mock_providers(), llm=llm, clock=_clock)

    result = graph.invoke(_initial_state(req))
    plan = result["final_plan"]

    assert plan is not None
    assert plan.status == "completed"
    assert plan.revision_count == 0
    assert plan.revision_history == []
    assert plan.budget_report is not None
    assert plan.budget_report.within_budget is True
    assert plan.selected_flight is not None
    assert plan.selected_stay is not None
    assert len(plan.day_plans) == req.days
    assert llm.flight_calls == 1
    assert llm.stay_calls == 1
    # Initial curation plus one bounded remaining-slack pass.
    assert llm.activity_calls == 2


def test_over_budget_triggers_negotiation_and_converges() -> None:
    # Probe floor for Bengaluru -> Goa (4 nights, 1 pax) is ~₹26.2k; ₹29k is feasible
    # but exceeds initial Round 0 nonstop+mid-stay selections (~₹33.9k), triggering negotiation.
    req = _make_request(budget_inr=29000)
    llm = CountingLLM()
    graph = build_trip_graph(providers=_mock_providers(), llm=llm, clock=_clock)

    result = graph.invoke(_initial_state(req))
    plan = result["final_plan"]

    assert plan is not None
    assert plan.status == "completed"
    assert 1 <= plan.revision_count <= 3
    assert len(plan.revision_history) == plan.revision_count
    assert plan.budget_report is not None
    assert plan.budget_report.within_budget is True
    assert plan.budget_report.total_minor <= req.budget_minor
    # Verify negotiation actually lowered total cost from Round 0.
    first_rev = plan.revision_history[0]
    assert first_rev.total_before_minor > req.budget_minor
    assert first_rev.total_after_minor is not None
    assert first_rev.total_after_minor < first_rev.total_before_minor


def test_impossible_budget_exits_infeasible_without_calling_workers() -> None:
    req = _make_request(budget_inr=5000)  # ₹5,000 cannot cover flights+stay+living
    llm = CountingLLM()
    graph = build_trip_graph(providers=_mock_providers(), llm=llm, clock=_clock)

    result = graph.invoke(_initial_state(req))
    plan = result["final_plan"]

    assert plan is not None
    assert plan.status == "infeasible"
    assert plan.feasibility is not None
    assert plan.feasibility.feasible is False
    assert plan.feasibility.shortfall_minor > 0
    assert len(plan.suggestions) >= 2
    assert llm.flight_calls == 0
    assert llm.stay_calls == 0
    assert llm.activity_calls == 0
    assert llm.optimizer_calls == 0


def test_cap_reached_returns_over_budget_with_exact_gap_at_revision_3() -> None:
    req = _make_request(budget_inr=29000)
    # Pick a valid but expensive flight ID on every round so total stays over budget.
    expensive_flight_id = MockFlightProvider().search_flights(req, allow_layovers=False)[-1].id
    llm = CountingLLM(forced_flight_id=expensive_flight_id)
    graph = build_trip_graph(providers=_mock_providers(), llm=llm, max_revisions=3, clock=_clock)

    result = graph.invoke(_initial_state(req))
    plan = result["final_plan"]

    assert plan is not None
    assert plan.status == "over_budget"
    assert plan.revision_count == 3
    assert len(plan.revision_history) == 3
    assert plan.budget_report is not None
    assert plan.budget_report.within_budget is False
    expected_gap = plan.budget_report.total_minor - req.budget_minor
    assert plan.budget_report.overrun_minor == expected_gap
    assert expected_gap > 0
    assert result["slack_pass_done"] is False


def test_targeted_rerun_one_worker_and_budget_check_once_per_round() -> None:
    # With activities fixed to free/empty and priority='flights', only 'stay' has slack
    # to cut in Round 1 -> Send must re-run ONLY accommodation_agent (1 worker).
    req = _make_request(budget_inr=31000, priority="flights")
    llm = CountingLLM(forced_activity_ids=[])
    graph = build_trip_graph(providers=_mock_providers(), llm=llm, clock=_clock)

    result = graph.invoke(_initial_state(req))
    plan = result["final_plan"]

    assert plan is not None
    assert plan.status == "completed"
    assert plan.revision_count == 1
    assert plan.revision_history[0].targeted_categories == ["stay"]
    assert llm.flight_calls == 1
    assert llm.activity_calls == 2
    assert llm.stay_calls == 2

    budget_checks = [ev for ev in result["events"] if ev.event_type == "budget_checked"]
    assert len(budget_checks) == 3  # initial round, revision round, slack verification
    assert budget_checks[0].payload["currency"] == req.currency
    assert budget_checks[0].payload["allocation"]["flights_minor"] >= 0
    assert budget_checks[0].payload["remaining_minor"] >= 0


def test_targeted_rerun_two_workers_and_budget_check_once_per_round() -> None:
    # With priority='flights' and budget=31000, flights stay protected while both
    # stay and activities get tightened -> Send re-runs exactly 2 workers.
    req = _make_request(budget_inr=31000, priority="flights")
    llm = CountingLLM()
    graph = build_trip_graph(providers=_mock_providers(), llm=llm, clock=_clock)

    result = graph.invoke(_initial_state(req))
    plan = result["final_plan"]

    assert plan is not None
    assert plan.status == "completed"
    assert plan.revision_count == 1
    assert set(plan.revision_history[0].targeted_categories) == {"stay", "activities"}
    assert llm.flight_calls == 1
    assert llm.stay_calls == 2
    assert llm.activity_calls == 3

    budget_checks = [ev for ev in result["events"] if ev.event_type == "budget_checked"]
    assert len(budget_checks) == 3  # initial round, revision round, slack verification


def test_hallucinated_candidate_id_is_rejected() -> None:
    req = _make_request(budget_inr=60000)
    llm = CountingLLM(forced_flight_id="hallucinated-flt-999")
    graph = build_trip_graph(providers=_mock_providers(), llm=llm, clock=_clock)

    result = graph.invoke(_initial_state(req))
    plan = result["final_plan"]

    assert plan is not None
    assert plan.status == "degraded"
    assert plan.selected_flight is None
    assert result["flight_result"].selected_id is None
    assert any(err.code == "hallucinated_id" for err in result["errors"])
    # Healthy workers still keep their partial state.
    assert plan.selected_stay is not None
    assert len(plan.day_plans) == req.days


@pytest.mark.parametrize("failure_mode", ["timeout", "empty", "rate_limit"])
def test_provider_failure_injection_degrades_gracefully(failure_mode: str) -> None:
    req = _make_request(budget_inr=60000)
    providers = ProviderBundle(
        flights=MockFlightProvider(failure_mode=failure_mode),  # type: ignore[arg-type]
        stays=MockStayProvider(),
        places=MockPlacesProvider(),
    )
    graph = build_trip_graph(providers=providers, llm=FakeLLM(), clock=_clock)

    result = graph.invoke(_initial_state(req))
    plan = result["final_plan"]

    assert plan is not None
    assert plan.status == "degraded"
    assert plan.selected_stay is not None
    assert len(plan.day_plans) == req.days
    if failure_mode != "empty":
        assert any(err.code == failure_mode for err in result["errors"])


def test_clock_injection_rejects_past_dates_relative_to_injected_clock() -> None:
    future_req = _make_request(budget_inr=50000)

    # Advance clock past the request's start_date to prove validate_input uses injected clock.
    def late_clock() -> date:
        return future_req.start_date + timedelta(days=2)

    graph = build_trip_graph(providers=_mock_providers(), llm=FakeLLM(), clock=late_clock)

    with pytest.raises(ValueError, match="past"):
        graph.invoke(_initial_state(future_req))


def test_property_revision_count_never_exceeds_3_across_random_budgets() -> None:
    rng = random.Random(42)
    graph = build_trip_graph(providers=_mock_providers(), llm=FakeLLM(), max_revisions=3, clock=_clock)

    for idx in range(20):
        budget_inr = rng.randint(5000, 120000)
        req = _make_request(budget_inr=budget_inr, destination="Goa" if idx % 2 == 0 else "Tokyo")
        result = graph.invoke(_initial_state(req, trip_id=f"prop-{idx}"))
        plan = result["final_plan"]
        assert plan is not None
        assert 0 <= plan.revision_count <= 3
        assert plan.status in {"completed", "infeasible", "over_budget", "degraded"}


class RetryThenSucceedLLM(FakeLLM):
    def __init__(self) -> None:
        super().__init__()
        self.flight_attempts = 0

    def select_flight(self, request, candidates, ceiling_minor, avoid_ids=None):
        self.flight_attempts += 1
        if self.flight_attempts == 1:
            raise LLMRateLimitError("temporary flight failure")
        return super().select_flight(request, candidates, ceiling_minor, avoid_ids=avoid_ids)


class AlwaysRetryFailLLM(FakeLLM):
    def select_flight(self, request, candidates, ceiling_minor, avoid_ids=None):
        raise LLMRateLimitError("persistent flight failure")


class DailyQuotaLLM(FakeLLM):
    def __init__(self) -> None:
        super().__init__()
        self.flight_attempts = 0

    def select_flight(self, request, candidates, ceiling_minor, avoid_ids=None):
        self.flight_attempts += 1
        raise LLMRateLimitError(
            "daily quota exhausted for model model-X", retryable=False
        )


def test_retryable_worker_retry_succeeds_then_completes() -> None:
    llm = RetryThenSucceedLLM()
    graph = build_trip_graph(providers=_mock_providers(), llm=llm, max_revisions=3, clock=_clock)
    req = _make_request(budget_inr=100000)

    result = graph.invoke(_initial_state(req, trip_id="retry-success"))

    assert result["final_plan"].status == "completed"
    assert llm.flight_attempts == 2
    assert result["retry_counts"]["flights"] == 1


def test_retryable_worker_retry_failure_stays_degraded_and_never_retries_twice() -> None:
    llm = AlwaysRetryFailLLM()
    graph = build_trip_graph(providers=_mock_providers(), llm=llm, max_revisions=3, clock=_clock)
    req = _make_request(budget_inr=100000)

    result = graph.invoke(_initial_state(req, trip_id="retry-failure"))

    assert result["final_plan"].status == "degraded"
    assert result["retry_counts"]["flights"] == 1


def test_daily_quota_failure_skips_worker_retry_and_degrades_with_model_message() -> None:
    llm = DailyQuotaLLM()
    graph = build_trip_graph(providers=_mock_providers(), llm=llm, max_revisions=3, clock=_clock)
    req = _make_request(budget_inr=100000)

    result = graph.invoke(_initial_state(req, trip_id="daily-quota"))

    assert result["final_plan"].status == "degraded"
    assert llm.flight_attempts == 1
    assert result["retry_counts"].get("flights", 0) == 0
    assert any(
        error.message == "daily quota exhausted for model model-X"
        and error.retryable is False
        for error in result["errors"]
    )
    assert any(
        "daily quota exhausted for model model-X" in warning
        for warning in result["final_plan"].warnings
    )


def test_slack_pass_is_bounded_and_keeps_plan_within_budget() -> None:
    req = _make_request(budget_inr=90000)
    llm = CountingLLM()
    graph = build_trip_graph(
        providers=_mock_providers(),
        llm=llm,
        activity_slack_threshold_minor=0,
        clock=_clock,
    )

    result = graph.invoke(_initial_state(req, trip_id="slack-pass"))
    plan = result["final_plan"]

    assert plan.status == "completed"
    assert plan.revision_count == 0
    assert plan.budget_report.within_budget
    assert plan.budget_report.total_minor <= req.budget_minor
    assert llm.activity_calls == 2
    assert sum(event.event_type == "agent_started" and event.agent == "budget"
               for event in result["events"]) == 1
    assert any(
        event.event_type == "agent_completed" and event.agent == "budget"
        for event in result["events"]
    )


def test_slack_pass_skips_degraded_plan() -> None:
    llm = DailyQuotaLLM()
    graph = build_trip_graph(
        providers=_mock_providers(), llm=llm,
        activity_slack_threshold_minor=0, clock=_clock
    )
    req = _make_request(budget_inr=90000)

    result = graph.invoke(_initial_state(req, trip_id="degraded-no-slack"))

    assert result["final_plan"].status == "degraded"
    assert llm.flight_attempts == 1
    assert result["slack_pass_done"] is False


def test_slack_pass_reverts_selection_that_would_exceed_trip_budget() -> None:
    class ExpensivePlaces(MockPlacesProvider):
        def search_activities(self, request):
            return [
                ActivityCandidate(
                    id=f"expensive-{idx}", name=f"Expensive {idx}", category="culture",
                    neighborhood="Central", lat=15.5, lon=73.8, duration_minutes=60,
                    price_minor=100_000_000, currency="INR", tier="premium", description="",
                )
                for idx in range(8)
            ]

    class SelectDuringSlack(CountingLLM):
        def curate_activities(self, request, candidates, ceiling_minor, avoid_ids=None):
            self.activity_calls += 1
            if self.activity_calls == 1:
                return ActivitySelection(day_plans=[], rationale="No initial activities.")
            return ActivitySelection(
                day_plans=[DayActivitySelection(day_index=1, candidate_ids=[candidates[0].id])],
                rationale="Deliberately over budget.",
                )

    req = _make_request(budget_inr=90000)
    llm = SelectDuringSlack()
    providers = ProviderBundle(
        flights=MockFlightProvider(), stays=MockStayProvider(), places=ExpensivePlaces()
    )
    result = build_trip_graph(
        providers=providers, llm=llm, activity_slack_threshold_minor=0, clock=_clock
    ).invoke(_initial_state(req, trip_id="slack-rollback"))

    plan = result["final_plan"]
    assert plan is not None
    assert plan.budget_report is not None
    assert plan.budget_report.total_minor <= req.budget_minor
    assert plan.budget_report.activities_minor == 0
    assert any("kept the prior plan" in warning for warning in plan.warnings)


def test_unaffordable_activity_minimum_keeps_plan_and_adds_warning() -> None:
    class PaidPlaces(MockPlacesProvider):
        def search_activities(self, request):
            return [
                ActivityCandidate(
                    id=f"paid-{idx}", name=f"Paid activity {idx}", category="culture",
                    neighborhood="Central", lat=15.5, lon=73.8, duration_minutes=90,
                    price_minor=500000, currency="INR", tier="mid", description="Paid",
                )
                for idx in range(8)
            ]

    providers = ProviderBundle(
        flights=MockFlightProvider(), stays=MockStayProvider(), places=PaidPlaces()
    )
    req = _make_request(budget_inr=29000)
    result = build_trip_graph(
        providers=providers, llm=FakeLLM(), activity_slack_threshold_minor=10**12,
        clock=_clock,
    ).invoke(_initial_state(req, trip_id="minimum-warning"))

    plan = result["final_plan"]
    assert plan is not None
    assert plan.status in {"completed", "over_budget"}
    assert any("Activity minimum not met" in warning for warning in plan.warnings)
    assert any(
        event.event_type == "warning" and "Activity minimum not met" in event.message
        for event in result["events"]
    )


@pytest.mark.parametrize(
    ("city", "budget_inr", "pace"),
    [
        ("Goa", 29000, "relaxed"),
        ("Jaipur", 90000, "balanced"),
        ("Tokyo", 150000, "packed"),
        ("Paris", 150000, "relaxed"),
        ("Bali", 90000, "packed"),
    ],
)
def test_final_activity_cost_matches_itinerary_and_budget_total(
    city: str, budget_inr: int, pace: str
) -> None:
    req = _make_request(budget_inr=budget_inr, destination=city).model_copy(
        update={
            "preferences": TripPreferences(
                pace=pace, interests=["culture", "food"]
            )
        }
    )
    result = build_trip_graph(
        providers=_mock_providers(), llm=FakeLLM(), clock=_clock
    ).invoke(_initial_state(req, trip_id=f"cost-{city}-{pace}"))
    plan = result["final_plan"]

    assert plan is not None
    if plan.budget_report is None:  # Early infeasible exit has no priced itinerary.
        assert plan.status == "infeasible"
        return
    itinerary_activity_cost = sum(
        item.cost_minor for day in plan.day_plans for item in day.items
    )
    report = plan.budget_report
    assert itinerary_activity_cost == report.activities_minor
    assert report.total_minor == (
        report.flights_minor
        + report.stay_minor
        + report.activities_minor
        + report.daily_living_minor
    )
    if report.within_budget:
        assert all(value >= 0 for value in report.per_category_slack.values())


def test_budget_check_removes_dropped_activities_from_cost_and_emits_debug_progress() -> None:
    req = _make_request(budget_inr=90000, nights=1)
    flight = MockFlightProvider().search_flights(req)[0].model_copy(
        update={
            "depart_at": datetime.combine(req.start_date, time(18, 0)),
            "arrival_at": datetime.combine(req.start_date, time(21, 0)),
            "duration_minutes": 120,
            "return_at": datetime.combine(req.end_date, time(10, 0)),
        }
    )
    activities = [
        ActivityCandidate(
            id=f"late-{idx}", name=f"Late activity {idx}", category="culture",
            neighborhood="Central", lat=15.5, lon=73.8, duration_minutes=60,
            price_minor=10000, currency="INR", tier="budget", description="",
            best_time_of_day="morning",
        )
        for idx in range(2)
    ]
    state = {
        "trip_id": "dropped-activity",
        "request": req,
        "allocation": CategoryAllocation(
            flights_minor=flight.price_minor, stay_minor=0,
            activities_minor=20000, daily_living_floor_minor=0,
        ),
        "flight_result": FlightResult(
            candidates=[flight], selected_id=flight.id, selected_cost_minor=flight.price_minor
        ),
        "activity_result": ActivityResult(
            candidates=activities,
            selected_ids=[activity.id for activity in activities],
            total_cost_minor=sum(activity.price_minor for activity in activities),
        ),
        "events": [],
    }

    result = budget_check(state)

    assert result["activity_result"].total_cost_minor == sum(
        item.cost_minor
        for day in result["activity_result"].day_plans
        for item in day.items
    )
    assert len(result["activity_result"].selected_ids) == 0
    assert any(event.event_type == "agent_progress" and event.payload.get("debug") for event in result["events"])
    assert result["budget_report"].activities_minor == result["activity_result"].total_cost_minor
    dropped_event = next(event for event in result["events"] if event.payload.get("debug"))
    assert "Late activity" in dropped_event.message
