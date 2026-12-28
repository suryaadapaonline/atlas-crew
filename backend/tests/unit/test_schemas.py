"""Unit tests for TripRequest and candidate validation schemas."""

from datetime import date, timedelta

import pytest
from pydantic import ValidationError

from app.schemas.trip_request import TripPreferences, TripRequest


def test_valid_trip_request_computes_nights_and_normalizes_interests() -> None:
    start = date.today() + timedelta(days=14)
    end = start + timedelta(days=4)
    req = TripRequest(
        origin="  Bengaluru ",
        destination="Goa",
        start_date=start,
        end_date=end,
        travelers=2,
        budget_minor=5000000,
        currency="INR",
        preferences=TripPreferences(interests=[" Food ", "CULTURE", ""]),
    )
    assert req.origin == "Bengaluru"
    assert req.nights == 4
    assert req.days == 5
    assert req.preferences.interests == ["food", "culture"]


def test_city_names_normalize_spaces_and_allow_unicode_letters() -> None:
    start = date.today() + timedelta(days=14)
    request = TripRequest(
        origin="  New   Delhi  ",
        destination="  श्रीनगर  ",
        start_date=start,
        end_date=start + timedelta(days=2),
        budget_minor=500000,
    )
    assert request.origin == "New Delhi"
    assert request.destination == "श्रीनगर"


@pytest.mark.parametrize("city", ["Goa`", "Goa!", "Goa/Beach", "Goa_", "Goa😀"])
def test_city_names_reject_unsupported_characters(city: str) -> None:
    start = date.today() + timedelta(days=14)
    with pytest.raises(ValidationError, match="Use only letters"):
        TripRequest(
            origin="Bengaluru",
            destination=city,
            start_date=start,
            end_date=start + timedelta(days=2),
            budget_minor=500000,
        )


def test_rejects_past_start_date() -> None:
    start = date.today() - timedelta(days=1)
    end = date.today() + timedelta(days=3)
    with pytest.raises(ValidationError, match="past"):
        TripRequest(
            origin="Delhi",
            destination="Jaipur",
            start_date=start,
            end_date=end,
            budget_minor=2000000,
        )


def test_rejects_zero_nights_and_reversed_dates() -> None:
    start = date.today() + timedelta(days=10)
    with pytest.raises(ValidationError, match="after start_date"):
        TripRequest(
            origin="Delhi",
            destination="Jaipur",
            start_date=start,
            end_date=start,
            budget_minor=2000000,
        )
    with pytest.raises(ValidationError, match="after start_date"):
        TripRequest(
            origin="Delhi",
            destination="Jaipur",
            start_date=start,
            end_date=start - timedelta(days=1),
            budget_minor=2000000,
        )


def test_rejects_same_origin_and_destination() -> None:
    start = date.today() + timedelta(days=10)
    with pytest.raises(ValidationError, match="different"):
        TripRequest(
            origin="Goa",
            destination="goa",
            start_date=start,
            end_date=start + timedelta(days=3),
            budget_minor=2000000,
        )


def test_rejects_non_positive_budget() -> None:
    start = date.today() + timedelta(days=10)
    with pytest.raises(ValidationError):
        TripRequest(
            origin="Mumbai",
            destination="Goa",
            start_date=start,
            end_date=start + timedelta(days=2),
            budget_minor=0,
        )
