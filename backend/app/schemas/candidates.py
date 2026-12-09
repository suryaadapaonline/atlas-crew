"""Normalized candidate models returned by travel providers."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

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
    depart_at: datetime
    return_at: datetime
    stops: int = Field(ge=0)
    duration_minutes: int = Field(gt=0)
    cabin_class: Literal["economy", "premium_economy", "business"] = "economy"
    price_minor: int = Field(ge=0, description="Total round-trip cost for all travelers.")
    currency: CurrencyCode
    tier: CandidateTier
    is_refundable: bool = False
    source: str = "mock"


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
