"""Unit tests for deterministic feasibility probe, budget report, and revision guards."""

from datetime import date, timedelta

from app.schemas.plan import CategoryAllocation, OptimizerAdvice, RevisionSuggestion
from app.schemas.trip_request import TripPreferences, TripRequest
from app.services.budget_math import (
    compute_budget_report,
    compute_initial_allocation,
    evaluate_feasibility,
    validate_or_rebalance_ceilings,
)


def _sample_request(budget_minor: int = 5000000, priority: str | None = None) -> TripRequest:
    start = date.today() + timedelta(days=20)
    return TripRequest(
        origin="Bengaluru",
        destination="Goa",
        start_date=start,
        end_date=start + timedelta(days=4),
        travelers=2,
        budget_minor=budget_minor,
        currency="INR",
        preferences=TripPreferences(priority_category=priority),  # type: ignore[arg-type]
    )


def test_feasibility_probe_flags_impossible_budget_with_shortfall() -> None:
    req = _sample_request(budget_minor=1500000)  # ₹15,000
    res = evaluate_feasibility(
        req,
        min_flight_minor=1200000,
        min_stay_minor=800000,
        min_activity_minor=0,
        daily_living_floor_minor=500000,
    )
    assert res.feasible is False
    assert res.floor_cost_minor == 2500000
    assert res.shortfall_minor == 1000000
    assert len(res.suggestions) >= 2


def test_initial_allocation_respects_floors_and_budget_cap() -> None:
    req = _sample_request(budget_minor=6000000, priority="stay")
    feas = evaluate_feasibility(
        req,
        min_flight_minor=1200000,
        min_stay_minor=800000,
        min_activity_minor=0,
        daily_living_floor_minor=600000,
    )
    assert feas.feasible is True
    alloc = compute_initial_allocation(
        req.budget_minor,
        feas,
        req.nights,
        priority_category=req.preferences.priority_category,
    )
    assert alloc.total_minor <= req.budget_minor
    assert alloc.flights_minor >= feas.min_flight_minor
    assert alloc.stay_minor >= feas.min_stay_minor
    assert alloc.activities_minor >= feas.min_activity_minor


def test_validate_or_rebalance_rejects_invalid_llm_advice_and_protects_priority() -> None:
    req = _sample_request(budget_minor=4000000, priority="stay")
    feas = evaluate_feasibility(
        req,
        min_flight_minor=1000000,
        min_stay_minor=900000,
        min_activity_minor=0,
        daily_living_floor_minor=500000,
    )
    alloc = compute_initial_allocation(req.budget_minor, feas, req.nights, "stay")

    # Current selections total 4,500,000 (over 4,000,000 budget by 500,000).
    report = compute_budget_report(
        req,
        alloc,
        flights_minor=1400000,
        stay_minor=1800000,
        activities_minor=800000,
        daily_living_minor=500000,
    )
    assert report.within_budget is False
    assert report.overrun_minor == 500000

    # Bogus advice pushes stay below floor -> must trigger deterministic fallback.
    bad_advice = OptimizerAdvice(
        overrun_minor=500000,
        suggestions=[
            RevisionSuggestion(
                category="stay",
                action="Cut stay below floor",
                estimated_saving_minor=1200000,
                rationale="Too aggressive",
            )
        ],
        recommended_ceilings=CategoryAllocation(
            flights_minor=1400000,
            stay_minor=400000,  # below min_stay_minor=900000!
            activities_minor=800000,
            daily_living_floor_minor=500000,
        ),
    )

    new_alloc, instructions, used_fallback = validate_or_rebalance_ceilings(
        bad_advice,
        report,
        alloc,
        feas,
        priority_category="stay",
    )
    assert used_fallback is True
    assert new_alloc.total_minor <= req.budget_minor
    assert new_alloc.stay_minor >= feas.min_stay_minor
    # Activities (first in escalation order) should be reduced before protected 'stay'.
    targeted = {inst.category for inst in instructions}
    assert "activities" in targeted


def test_validate_or_rebalance_accepts_valid_llm_advice() -> None:
    req = _sample_request(budget_minor=4000000)
    feas = evaluate_feasibility(
        req,
        min_flight_minor=1000000,
        min_stay_minor=800000,
        min_activity_minor=0,
        daily_living_floor_minor=500000,
    )
    alloc = compute_initial_allocation(req.budget_minor, feas, req.nights)
    report = compute_budget_report(
        req,
        alloc,
        flights_minor=1400000,
        stay_minor=1700000,
        activities_minor=700000,
        daily_living_minor=500000,
    )
    good_advice = OptimizerAdvice(
        overrun_minor=300000,
        suggestions=[
            RevisionSuggestion(
                category="activities",
                action="Swap to free heritage walks",
                estimated_saving_minor=300000,
                rationale="Saves 3,000 INR without changing stay or flights.",
            )
        ],
        recommended_ceilings=CategoryAllocation(
            flights_minor=1400000,
            stay_minor=1700000,
            activities_minor=400000,
            daily_living_floor_minor=500000,
        ),
    )
    new_alloc, instructions, used_fallback = validate_or_rebalance_ceilings(
        good_advice, report, alloc, feas
    )
    assert used_fallback is False
    assert new_alloc.activities_minor == 400000
    assert [i.category for i in instructions] == ["activities"]
