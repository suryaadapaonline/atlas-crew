"""Unit tests for itinerary sequencing and FastAPI healthcheck."""

from datetime import date, datetime, time, timedelta

from fastapi.testclient import TestClient

from app.main import create_app
from app.providers.mock.adapters import (
    MockFlightProvider,
    MockPlacesProvider,
    MockStayProvider,
)
from app.schemas.candidates import ActivityCandidate
from app.schemas.trip_request import TripPreferences, TripRequest
from app.services.itinerary_sequencer import sequence_itinerary


def test_sequence_itinerary_clips_arrival_and_departure_days() -> None:
    start = date.today() + timedelta(days=10)
    end = start + timedelta(days=2)
    req = TripRequest(
        origin="Mumbai",
        destination="Goa",
        start_date=start,
        end_date=end,
        travelers=1,
        budget_minor=4000000,
        currency="INR",
        preferences=TripPreferences(pace="balanced"),
    )
    flight = MockFlightProvider().search_flights(req)[1]
    # Force an afternoon arrival on Day 1 and early afternoon return on Day 3.
    flight = flight.model_copy(
        update={
            "depart_at": datetime.combine(start, time(12, 0)),
            "arrival_at": datetime.combine(start, time(13, 30)),
            "duration_minutes": 90,
            "return_at": datetime.combine(end, time(13, 30)),
        }
    )
    stay = MockStayProvider().search_stays(req)[0]
    activities = MockPlacesProvider().search_activities(req)[:6]

    day_plans = sequence_itinerary(req, activities, stay, flight)
    assert len(day_plans) == 3
    # Day 1 items cannot start before arrival + 60m transfer (14:30).
    for item in day_plans[0].items:
        assert item.start_time >= "14:30"
    # Final day items must finish before return_at - 150m buffer (11:00).
    for item in day_plans[-1].items:
        assert item.end_time <= "11:00"


def test_sequence_itinerary_meets_minimums_on_full_and_partial_days() -> None:
    start = date.today() + timedelta(days=10)
    req = TripRequest(
        origin="Mumbai", destination="Goa", start_date=start,
        end_date=start + timedelta(days=3), travelers=1,
        budget_minor=4000000, currency="INR",
        preferences=TripPreferences(pace="balanced"),
    )
    candidates = [
        ActivityCandidate(
            id=f"free-{idx}", name=f"Free activity {idx}", category="sightseeing",
            description="Free", neighborhood="Central", lat=15.5, lon=73.8,
            price_minor=0, duration_minutes=60, best_time_of_day="any",
            currency="INR", tier="budget", source="curated-provider",
        )
        for idx in range(8)
    ]

    plans = sequence_itinerary(req, candidates, None, None)

    counts = [len(day.items) for day in plans]
    assert all(item.source == "curated-provider" for day in plans for item in day.items)
    assert counts[0] >= 1
    assert counts[1:3] == [2, 2]
    assert counts[-1] >= 1


def test_partial_day_minimum_can_be_zero_when_flight_window_has_no_fit() -> None:
    start = date.today() + timedelta(days=10)
    req = TripRequest(
        origin="Mumbai", destination="Goa", start_date=start,
        end_date=start + timedelta(days=1), travelers=1,
        budget_minor=4000000, currency="INR",
        preferences=TripPreferences(pace="balanced"),
    )
    candidate = ActivityCandidate(
        id="long", name="Long activity", category="sightseeing", description="",
        neighborhood="Central", lat=15.5, lon=73.8, price_minor=0,
        duration_minutes=120, best_time_of_day="morning", currency="INR", tier="budget",
    )
    flight = MockFlightProvider().search_flights(req)[0].model_copy(
        update={
            "depart_at": datetime.combine(start, time(18, 0)),
            "arrival_at": datetime.combine(start, time(21, 0)),
            "duration_minutes": 120,
            "return_at": datetime.combine(req.end_date, time(20, 0)),
        }
    )

    plans = sequence_itinerary(req, [candidate], None, flight)

    assert [len(day.items) for day in plans] == [0, 1]


def test_health_endpoint() -> None:
    client = TestClient(create_app())
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["provider_mode"] == "mock"
