"""Trip request input validation schemas."""

import unicodedata
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, ValidationInfo, field_validator, model_validator

CurrencyCode = Literal["INR", "USD", "EUR", "GBP", "JPY"]
Pace = Literal["relaxed", "balanced", "packed"]
StayType = Literal["any", "hostel", "boutique", "hotel", "resort", "apartment"]
PriorityCategory = Literal["flights", "stay", "activities"]

CITY_PUNCTUATION = frozenset(".,'’-()")


def normalize_city(value: str) -> str:
    """Collapse whitespace and allow Unicode letters, decimal digits and city punctuation."""
    cleaned = " ".join(value.split())
    if not 2 <= len(cleaned) <= 80:
        raise ValueError("City name must contain 2 to 80 characters.")
    if any(
        char != " " and char not in CITY_PUNCTUATION
        and unicodedata.category(char)[:1] not in ("L", "M")
        and unicodedata.category(char) != "Nd"
        for char in cleaned
    ):
        raise ValueError("Use only letters, digits, spaces, and . , ' ’ - ( ) in city names.")
    return cleaned


class TripPreferences(BaseModel):
    """User travel preferences guiding specialist agent selection."""

    pace: Pace = "balanced"
    interests: list[str] = Field(default_factory=lambda: ["culture", "food"])
    stay_type: StayType = "any"
    dietary_notes: str = Field(default="", max_length=240)
    mobility_notes: str = Field(default="", max_length=240)
    priority_category: PriorityCategory | None = None

    @field_validator("interests")
    @classmethod
    def normalize_interests(cls, values: list[str]) -> list[str]:
        cleaned = [item.strip().lower() for item in values if item.strip()]
        return cleaned or ["culture", "food"]


class TripRequest(BaseModel):
    """Validated user request for planning a single-destination round-trip."""

    origin: str = Field(min_length=2, max_length=80)
    destination: str = Field(min_length=2, max_length=80)
    start_date: date
    end_date: date
    travelers: int = Field(default=1, ge=1, le=12)
    budget_minor: int = Field(gt=0, description="Total trip budget in minor units (e.g. paise/cents).")
    currency: CurrencyCode = "INR"
    preferences: TripPreferences = Field(default_factory=TripPreferences)
    idempotency_key: str | None = Field(default=None, max_length=128)

    @field_validator("origin", "destination", mode="before")
    @classmethod
    def strip_city(cls, value: object) -> object:
        return normalize_city(value) if isinstance(value, str) else value

    @model_validator(mode="after")
    def validate_trip_dates_and_route(self, info: ValidationInfo) -> "TripRequest":
        ctx_today = info.context.get("today") if isinstance(info.context, dict) else None
        today = ctx_today if isinstance(ctx_today, date) else date.today()
        if self.start_date < today:
            raise ValueError("start_date cannot be in the past.")
        if self.end_date <= self.start_date:
            raise ValueError("end_date must be after start_date (at least 1 night).")
        if self.origin.casefold() == self.destination.casefold():
            raise ValueError("origin and destination must be different.")
        return self

    @property
    def nights(self) -> int:
        return (self.end_date - self.start_date).days

    @property
    def days(self) -> int:
        return self.nights + 1
