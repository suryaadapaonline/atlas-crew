"""Deterministic, price-elastic mock implementations of Flight, Stay, and Places providers."""

from datetime import datetime, time, timedelta
from typing import Literal

from app.providers.base import ProviderError
from app.providers.mock.catalog import (
    AREA_COORDINATES,
    activity_specs,
    deterministic_hash_int,
    flight_base_usd_minor,
    resolve_city_profile,
    scale_usd_minor_to_trip,
)
from app.schemas.candidates import (
    ActivityCandidate,
    CandidateTier,
    ConcreteStayType,
    FlightCandidate,
    StayCandidate,
    TimeOfDay,
)
from app.schemas.trip_request import TripRequest
from app.services.money import convert_minor
from app.services.timezones import arrival_local_time, timezone_name_for_city

FailureMode = Literal["none", "timeout", "empty", "rate_limit"]


def _maybe_inject_failure(provider_name: str, failure_mode: FailureMode) -> None:
    if failure_mode == "timeout":
        raise ProviderError(provider_name, "timeout", f"{provider_name} timed out.")
    if failure_mode == "rate_limit":
        raise ProviderError(provider_name, "rate_limit", f"{provider_name} returned 429.")


class MockFlightProvider:
    """Deterministic round-trip flight provider with budget/mid/premium tiers."""

    def __init__(self, failure_mode: FailureMode = "none") -> None:
        self.failure_mode = failure_mode

    def search_flights(
        self,
        request: TripRequest,
        max_price_minor: int | None = None,
        allow_layovers: bool = True,
        widen_days: int = 0,
    ) -> list[FlightCandidate]:
        _maybe_inject_failure("mock_flights", self.failure_mode)
        if self.failure_mode == "empty":
            return []

        profile = resolve_city_profile(request.destination)
        base_usd = flight_base_usd_minor(request)
        depart_date = request.start_date + timedelta(days=widen_days)
        return_date = request.end_date + timedelta(days=widen_days)

        # Tier definitions: (code, tier, stops, price_pct, duration_min, depart_hr, return_hr, refundable)
        specs: list[tuple[str, CandidateTier, int, int, int, int, int, bool]] = [
            ("flt-budget-1", "budget", 1, 75, 290, 5, 22, False),
            ("flt-budget-2", "budget", 1, 86, 240, 14, 19, False),
            ("flt-mid-1", "mid", 0, 108, 165, 9, 18, False),
            ("flt-mid-2", "mid", 0, 122, 160, 11, 20, True),
            ("flt-prem-1", "premium", 0, 168, 155, 10, 19, True),
        ]

        candidates: list[FlightCandidate] = []
        origin_timezone = timezone_name_for_city(request.origin)
        destination_timezone = timezone_name_for_city(
            request.destination, fallback_city=request.origin
        )
        for idx, (code, tier, stops, pct, dur, dep_h, ret_h, refundable) in enumerate(specs):
            if not allow_layovers and stops > 0:
                continue
            per_pax_usd = (base_usd * pct) // 100
            total_minor = convert_minor(
                per_pax_usd * request.travelers,
                "USD",
                request.currency,
            )
            if max_price_minor is not None and total_minor > max_price_minor:
                continue

            airline = profile.airlines[idx % len(profile.airlines)]
            num = 100 + deterministic_hash_int(f"{request.origin}:{request.destination}:{code}", 899)
            candidates.append(
                FlightCandidate(
                    id=f"{code}-{request.start_date.isoformat()}",
                    airline=airline,
                    flight_number=f"{airline[:2].upper()}{num}",
                    origin=request.origin,
                    destination=request.destination,
                    depart_at=datetime.combine(depart_date, time(dep_h, 30)),
                    arrival_at=arrival_local_time(
                        datetime.combine(depart_date, time(dep_h, 30)),
                        dur,
                        origin_timezone,
                        destination_timezone,
                    ),
                    return_at=datetime.combine(return_date, time(ret_h, 15)),
                    return_arrival_at=arrival_local_time(
                        datetime.combine(return_date, time(ret_h, 15)),
                        dur,
                        destination_timezone,
                        origin_timezone,
                    ),
                    departure_timezone=origin_timezone,
                    destination_timezone=destination_timezone,
                    stops=stops,
                    duration_minutes=dur,
                    cabin_class="business" if tier == "premium" else "economy",
                    price_minor=total_minor,
                    currency=request.currency,
                    tier=tier,
                    is_refundable=refundable,
                    source="mock",
                )
            )

        return sorted(candidates, key=lambda c: c.price_minor)


class MockStayProvider:
    """Deterministic lodging provider spanning budget, mid, and premium tiers."""

    def __init__(self, failure_mode: FailureMode = "none") -> None:
        self.failure_mode = failure_mode

    def search_stays(
        self,
        request: TripRequest,
        max_total_minor: int | None = None,
        widen_area: bool = False,
    ) -> list[StayCandidate]:
        _maybe_inject_failure("mock_stays", self.failure_mode)
        if self.failure_mode == "empty":
            return []

        profile = resolve_city_profile(request.destination)
        # Rooms scale softly with travelers (2 guests per room).
        rooms = max(1, (request.travelers + 1) // 2)

        # (id, name_suffix, stay_type, neighborhood, lat_off, lon_off, rating, usd_night_base, tier, amenities)
        specs: list[
            tuple[
                str,
                str,
                ConcreteStayType,
                str,
                float,
                float,
                float,
                int,
                CandidateTier,
                list[str],
            ]
        ] = [
            (
                "stay-budget-1",
                "Transit Inn & Hostel",
                "hostel",
                profile.outer_neighborhood,
                0.028,
                -0.022,
                4.1,
                3800,
                "budget",
                ["wifi", "lockers", "metro-access"],
            ),
            (
                "stay-budget-2",
                "Guesthouse Courtyard",
                "apartment",
                profile.mid_neighborhood,
                0.014,
                0.012,
                4.3,
                5600,
                "budget",
                ["wifi", "kitchenette", "ac"],
            ),
            (
                "stay-mid-1",
                "Cityline Boutique Hotel",
                "boutique",
                profile.mid_neighborhood,
                0.009,
                -0.008,
                4.5,
                9200,
                "mid",
                ["wifi", "breakfast", "ac", "24h-desk"],
            ),
            (
                "stay-mid-2",
                "Central Heritage Stay",
                "hotel",
                profile.central_neighborhood,
                0.003,
                0.004,
                4.6,
                12000,
                "mid",
                ["wifi", "breakfast", "gym", "central"],
            ),
            (
                "stay-prem-1",
                "Grand Quarter Resort & Spa",
                "resort",
                profile.central_neighborhood,
                0.001,
                -0.002,
                4.9,
                21500,
                "premium",
                ["wifi", "breakfast", "pool", "spa", "concierge"],
            ),
        ]

        candidates: list[StayCandidate] = []
        for stay_idx, (
            code,
            suffix,
            stay_type,
            neighborhood,
            lat_off,
            lon_off,
            rating,
            usd_night,
            tier,
            amenities,
        ) in enumerate(specs):
            if not widen_area and neighborhood == profile.outer_neighborhood and max_total_minor is None:
                continue

            nightly_minor = scale_usd_minor_to_trip(
                usd_night,
                profile.cost_index_percent,
                request.currency,
                multiplier=rooms,
            )
            total_minor = nightly_minor * request.nights
            if max_total_minor is not None and total_minor > max_total_minor:
                continue

            candidates.append(
                StayCandidate(
                    id=f"{code}-{profile.name.casefold().replace(' ', '-')}",
                    name=f"{profile.name} {suffix}",
                    stay_type=stay_type,
                    neighborhood=neighborhood,
                    lat=round(AREA_COORDINATES.get(neighborhood, (profile.lat, profile.lon))[0] + 0.0002 + stay_idx * 0.00013, 6),
                    lon=round(AREA_COORDINATES.get(neighborhood, (profile.lat, profile.lon))[1] + 0.0002 + stay_idx * 0.00013, 6),
                    rating=rating,
                    nightly_rate_minor=nightly_minor,
                    total_price_minor=total_minor,
                    currency=request.currency,
                    amenities=amenities,
                    tier=tier,
                    source="mock",
                )
            )

        return sorted(candidates, key=lambda c: c.total_price_minor)


class MockPlacesProvider:
    """Deterministic activities & POI provider with free and paid tiers."""

    def __init__(self, failure_mode: FailureMode = "none") -> None:
        self.failure_mode = failure_mode

    def search_activities(
        self,
        request: TripRequest,
        max_total_minor: int | None = None,
    ) -> list[ActivityCandidate]:
        _maybe_inject_failure("mock_places", self.failure_mode)
        if self.failure_mode == "empty":
            return []

        profile = resolve_city_profile(request.destination)
        candidates: list[ActivityCandidate] = []

        for idx, (name, category, tod, dur, usd_pp, neighborhood, desc, lat, lon) in enumerate(
            activity_specs(profile)
        ):
            price_minor = (
                0
                if usd_pp == 0
                else scale_usd_minor_to_trip(
                    usd_pp,
                    profile.cost_index_percent,
                    request.currency,
                    multiplier=request.travelers,
                )
            )
            if max_total_minor is not None and price_minor > max_total_minor:
                continue

            tier: CandidateTier = (
                "budget" if usd_pp <= 800 else ("mid" if usd_pp <= 3000 else "premium")
            )
            time_of_day: TimeOfDay = tod  # type: ignore[assignment]

            candidates.append(
                ActivityCandidate(
                    id=f"act-{profile.name.casefold().replace(' ', '-')}-{idx + 1}",
                    name=name,
                    category=category,
                    neighborhood=neighborhood,
                    lat=lat,
                    lon=lon,
                    duration_minutes=dur,
                    price_minor=price_minor,
                    currency=request.currency,
                    best_time_of_day=time_of_day,
                    tier=tier,
                    description=desc,
                    source="mock",
                )
            )

        return sorted(candidates, key=lambda c: c.price_minor)
