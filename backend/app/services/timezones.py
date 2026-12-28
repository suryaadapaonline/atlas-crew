"""IANA timezone names used by the deterministic mock travel adapters."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

CITY_TIMEZONES: dict[str, str] = {
    "goa": "Asia/Kolkata",
    "jaipur": "Asia/Kolkata",
    "bengaluru": "Asia/Kolkata",
    "bangalore": "Asia/Kolkata",
    "mumbai": "Asia/Kolkata",
    "delhi": "Asia/Kolkata",
    "chennai": "Asia/Kolkata",
    "kolkata": "Asia/Kolkata",
    "hyderabad": "Asia/Kolkata",
    "tokyo": "Asia/Tokyo",
    "paris": "Europe/Paris",
    "bali": "Asia/Makassar",
    "reykjavik": "Atlantic/Reykjavik",
}


def timezone_name_for_city(city: str, *, fallback_city: str | None = None) -> str:
    """Use the origin's known zone when a mock destination has no mapped zone."""
    known = CITY_TIMEZONES.get(city.strip().casefold())
    if known:
        return known
    return CITY_TIMEZONES.get(fallback_city.strip().casefold(), "Etc/UTC") if fallback_city else "Etc/UTC"


def arrival_local_time(
    depart_local: datetime,
    duration_minutes: int,
    departure_timezone: str,
    destination_timezone: str,
) -> datetime:
    """Convert an elapsed flight duration into the destination's local wall time."""
    departure = depart_local.replace(tzinfo=ZoneInfo(departure_timezone))
    arrival_utc = departure.astimezone(UTC) + timedelta(minutes=duration_minutes)
    return arrival_utc.astimezone(ZoneInfo(destination_timezone)).replace(tzinfo=None)
