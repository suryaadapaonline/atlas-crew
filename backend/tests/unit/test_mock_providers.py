"""Unit tests for deterministic, price-elastic mock providers."""

from collections import Counter
from datetime import date, timedelta

import pytest

from app.providers.base import ProviderError
from app.providers.mock.adapters import (
    MockFlightProvider,
    MockPlacesProvider,
    MockStayProvider,
)
from app.providers.mock.catalog import AREA_COORDINATES, activity_specs, resolve_city_profile
from app.schemas.trip_request import TripRequest
from app.services.itinerary_sequencer import minimum_activity_counts, sequence_itinerary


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


def test_mock_flight_times_are_explicit_naive_local_wall_times() -> None:
    req = _req(destination="Paris")
    flight = MockFlightProvider().search_flights(req)[0]
    encoded = flight.model_dump_json()

    assert flight.depart_at.tzinfo is None
    assert flight.arrival_at is not None and flight.arrival_at.tzinfo is None
    assert flight.return_at.tzinfo is None
    assert flight.return_arrival_at is not None and flight.return_arrival_at.tzinfo is None
    assert flight.departure_timezone == "Asia/Kolkata"
    assert flight.destination_timezone == "Europe/Paris"
    assert "Z" not in encoded


def test_unknown_destination_uses_origin_timezone_for_both_flight_legs_and_days() -> None:
    req = _req(destination="Unmapped City")
    flight = MockFlightProvider().search_flights(req)[0]
    assert flight.departure_timezone == "Asia/Kolkata"
    assert flight.destination_timezone == "Asia/Kolkata"
    assert flight.return_arrival_at is not None
    assert flight.return_arrival_at > flight.return_at
    plans = sequence_itinerary(req, [], None, flight)
    assert all(day.timezone == "Asia/Kolkata" for day in plans)


def test_curated_city_lookup_ignores_case_and_surrounding_spaces() -> None:
    assert resolve_city_profile(" goa ").name == "Goa"
    assert resolve_city_profile("GOA").name == "Goa"
    assert resolve_city_profile("  goa  ").name == "Goa"


def test_activity_times_are_documented_in_destination_local_timezone() -> None:
    req = _req(destination="Tokyo")
    plans = sequence_itinerary(
        req,
        MockPlacesProvider().search_activities(req)[:2],
        None,
        MockFlightProvider().search_flights(req)[0],
    )

    assert all(day.timezone == "Asia/Tokyo" for day in plans)
    assert all("Z" not in day.model_dump_json() for day in plans)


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


@pytest.mark.parametrize("city", ["Goa", "Jaipur", "Tokyo", "Paris", "Bali", "Reykjavik"])
def test_every_catalog_entry_has_an_area_and_interest_coverage(city: str) -> None:
    profile = resolve_city_profile(city)
    specs = activity_specs(profile)
    categories = Counter(spec[1] for spec in specs)
    free_count = sum(spec[4] == 0 for spec in specs)

    assert all(spec[5].strip() for spec in specs)
    assert all(count >= 2 for count in categories.values())
    assert free_count >= sum(minimum_activity_counts(_req(city), []).values())


@pytest.mark.parametrize("city", ["Goa", "Bali"])
def test_beach_destinations_have_multiple_free_beach_candidates(city: str) -> None:
    specs = activity_specs(resolve_city_profile(city))
    beach_candidates = [spec for spec in specs if spec[1] == "beaches"]

    assert len(beach_candidates) >= 2
    assert sum(spec[4] == 0 for spec in beach_candidates) >= 2


def test_known_goa_activity_areas_are_not_assigned_cyclically() -> None:
    specs = {spec[0]: spec[5] for spec in activity_specs(resolve_city_profile("Goa"))}

    assert specs["Mapusa Friday Spice Market"] == "Mapusa"
    assert specs["Chapora Fort Sunset Viewpoint"] == "Vagator"
    assert specs["Old Goa Basilica & Museum"] == "Old Goa"

    candidates = {candidate.name: candidate for candidate in MockPlacesProvider().search_activities(_req())}
    assert candidates["Mapusa Friday Spice Market"].neighborhood == "Mapusa"


@pytest.mark.parametrize("city", ["Goa", "Jaipur", "Tokyo", "Paris", "Bali", "Reykjavik"])
def test_catalog_places_have_distinct_coordinates_near_their_stated_areas(city: str) -> None:
    request = _req(city)
    places = MockPlacesProvider().search_activities(request)
    stays = MockStayProvider().search_stays(request, widen_area=True)
    named_coords = [(p.name, p.lat, p.lon) for p in [*places, *stays]]
    assert len({(lat, lon) for _, lat, lon in named_coords}) == len(named_coords)
    profile = resolve_city_profile(city)
    for activity in places:
        area_lat, area_lon = AREA_COORDINATES.get(activity.neighborhood, (profile.lat, profile.lon))
        assert abs(activity.lat - area_lat) < 0.02
        assert abs(activity.lon - area_lon) < 0.02
