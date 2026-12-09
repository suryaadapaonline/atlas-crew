"""Typed protocols for flight, stay, and activity providers."""

from typing import Protocol, runtime_checkable

from app.schemas.candidates import ActivityCandidate, FlightCandidate, StayCandidate
from app.schemas.trip_request import TripRequest


class ProviderError(RuntimeError):
    """Raised when an upstream travel provider fails or times out."""

    def __init__(self, provider: str, code: str, message: str) -> None:
        super().__init__(message)
        self.provider = provider
        self.code = code


@runtime_checkable
class FlightProvider(Protocol):
    """Interface for searching normalized round-trip flight candidates."""

    def search_flights(
        self,
        request: TripRequest,
        max_price_minor: int | None = None,
        allow_layovers: bool = True,
        widen_days: int = 0,
    ) -> list[FlightCandidate]:
        """Return round-trip flight candidates in trip currency minor units."""
        ...


@runtime_checkable
class StayProvider(Protocol):
    """Interface for searching normalized lodging candidates."""

    def search_stays(
        self,
        request: TripRequest,
        max_total_minor: int | None = None,
        widen_area: bool = False,
    ) -> list[StayCandidate]:
        """Return lodging candidates priced for the full stay duration."""
        ...


@runtime_checkable
class PlacesProvider(Protocol):
    """Interface for searching normalized destination activities and POIs."""

    def search_activities(
        self,
        request: TripRequest,
        max_total_minor: int | None = None,
    ) -> list[ActivityCandidate]:
        """Return activity candidates in trip currency minor units."""
        ...
