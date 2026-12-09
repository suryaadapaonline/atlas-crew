"""Unit tests for deterministic, price-elastic mock providers."""

from datetime import date, timedelta

import pytest

from app.providers.base import ProviderError
from app.providers.mock.adapters import (
    MockFlightProvider,
    MockPlacesProvider,
    MockStayProvider,
)
from app.schemas.trip_request import TripRequest


def _req(destination: str = "Goa", currency: str = "INR") -> TripRequest:
    start = date.today() + timedelta(days=15)
    return TripRequest(
        origin="Bengaluru",
        destination=destination,
        start_date=start,
        end_date=start + timedelta(days=4),
        travelers=2,
        budget_minor=6000000,
        currency=currency,  # type: ignore[arg-type]
    )


def test_mock_providers_are_deterministic() -> None:
    req = _req()
    f1 = MockFlightProvider().search_flights(req)
    f2 = MockFlightProvider().search_flights(req)
    assert [c.id for c in f1] == [c.id for c in f2]
    assert [c.price_minor for c in f1] == [c.price_minor for c in f2]


def test_mock_providers_are_price_elastic_and_respect_filters() -> None:
    req = _req()
    flights_all = MockFlightProvider().search_flights(req, allow_layovers=True)
    flights_nonstop = MockFlightProvider().search_flights(req, allow_layovers=False)
    assert all(f.stops == 0 for f in flights_nonstop)
    assert flights_all[0].price_minor < flights_nonstop[0].price_minor

    stays_standard = MockStayProvider().search_stays(req, widen_area=False)
    stays_widened = MockStayProvider().search_stays(req, widen_area=True)
    assert len(stays_widened) > len(stays_standard)
    assert stays_widened[0].total_price_minor < stays_standard[0].total_price_minor

    activities_free = MockPlacesProvider().search_activities(req, max_total_minor=0)
    assert len(activities_free) >= 2
    assert all(a.price_minor == 0 for a in activities_free)


def test_mock_providers_support_custom_cities_and_failure_injection() -> None:
    custom_req = _req(destination="Reykjavik", currency="USD")
    flights = MockFlightProvider().search_flights(custom_req)
    stays = MockStayProvider().search_stays(custom_req)
    activities = MockPlacesProvider().search_activities(custom_req)
    assert flights and stays and activities

    with pytest.raises(ProviderError, match="timed out"):
        MockFlightProvider(failure_mode="timeout").search_flights(custom_req)
    assert MockStayProvider(failure_mode="empty").search_stays(custom_req) == []
