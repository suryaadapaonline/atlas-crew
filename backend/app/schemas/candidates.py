"""Normalized candidate models returned by travel providers."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.schemas.trip_request import CurrencyCode

CandidateTier = Literal["budget", "mid", "premium"]
TimeOfDay = Literal["morning", "afternoon", "evening", "any"]
ConcreteStayType = Literal["hostel", "boutique", "hotel", "resort", "apartment"]


class FlightCandidate(BaseModel):
    """Round-trip flight candidate normalized into trip currency minor units."""

    id: str
    airline: str
    flight_number: str
    origin: str
    destination: str
    depart_at: datetime = Field(
        description="Naive local wall-clock departure time in departure_timezone."
    )
    arrival_at: datetime | None = Field(
        default=None,
        description="Naive local wall-clock arrival time in destination_timezone.",
    )
    return_at: datetime = Field(
        description="Naive local wall-clock return departure time in destination_timezone."
    )
    return_arrival_at: datetime | None = Field(
        default=None,
        description="Naive local wall-clock return arrival time in departure_timezone.",
    )
    departure_timezone: str = Field(default="Etc/UTC", description="IANA timezone for depart_at.")
    destination_timezone: str = Field(
        default="Etc/UTC",
        description="IANA timezone for arrival_at and return_at.",
    )
    stops: int = Field(ge=0)
    duration_minutes: int = Field(gt=0)
    cabin_class: Literal["economy", "premium_economy", "business"] = "economy"
    price_minor: int = Field(ge=0, description="Total round-trip cost for all travelers.")
    currency: CurrencyCode
    tier: CandidateTier
    is_refundable: bool = False
    source: str = "mock"

    @model_validator(mode="after")
    def require_naive_local_times(self) -> "FlightCandidate":
        """Prevent local wall-clock fields from being serialized with a false UTC suffix."""
        if any(
            value is not None and value.tzinfo is not None
            for value in (self.depart_at, self.arrival_at, self.return_at, self.return_arrival_at)
        ):
            raise ValueError("Flight times must be naive local wall-clock values with timezone fields.")
        return self


class StayCandidate(BaseModel):
    """Continuous lodging candidate for the entire trip duration."""

    id: str
    name: str
    stay_type: ConcreteStayType = "hotel"
    neighborhood: str
    lat: float
    lon: float
    rating: float = Field(ge=0.0, le=5.0)
    nightly_rate_minor: int = Field(ge=0)
    total_price_minor: int = Field(ge=0, description="Total stay cost for all nights and travelers.")
    currency: CurrencyCode
    amenities: list[str] = Field(default_factory=list)
    tier: CandidateTier
    source: str = "mock"


class ActivityCandidate(BaseModel):
    """Point-of-interest or experience candidate."""

    id: str
    name: str
    category: str
    neighborhood: str
    lat: float
    lon: float
    duration_minutes: int = Field(gt=0, le=720)
    price_minor: int = Field(ge=0, description="Total activity cost for all travelers.")
    currency: CurrencyCode
    best_time_of_day: TimeOfDay = "any"
    tier: CandidateTier
    description: str
    source: str = "mock"
