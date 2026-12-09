"""Provider bundle registry supporting mock and future live provider modes."""

from dataclasses import dataclass

from app.config import Settings
from app.providers.base import FlightProvider, PlacesProvider, StayProvider
from app.providers.mock.adapters import (
    MockFlightProvider,
    MockPlacesProvider,
    MockStayProvider,
)


@dataclass(frozen=True)
class ProviderBundle:
    """Resolved flight, stay, and activity provider adapters."""

    flights: FlightProvider
    stays: StayProvider
    places: PlacesProvider


def get_providers(settings: Settings) -> ProviderBundle:
    """Build provider bundle from runtime config (mock in M1-M6, live fallback in M7)."""
    if settings.provider_mode == "mock":
        return ProviderBundle(
            flights=MockFlightProvider(),
            stays=MockStayProvider(),
            places=MockPlacesProvider(),
        )
    raise NotImplementedError("Live providers will be added in Milestone 7.")
