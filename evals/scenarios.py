"""Seeded scenarios using the real application's feasibility floor."""

import random
from datetime import date, timedelta

from app.providers.mock.adapters import MockFlightProvider, MockPlacesProvider, MockStayProvider
from app.providers.registry import ProviderBundle
from app.schemas.trip_request import TripRequest
from evals.oracle import minimum_total

TODAY = date(2027, 1, 1)
CITIES = ("Goa", "Jaipur", "Tokyo", "Paris", "Bali", "Lisbon", "Seoul", "Nairobi")
TIERS = (
    "below_floor",
    "very_tight",
    "tight",
    "comfortable",
    "loose",
    "razor_thin",
    "cheapest_only",
)


def providers(mode="none"):
    return ProviderBundle(
        MockFlightProvider(mode), MockStayProvider(mode), MockPlacesProvider(mode)
    )


def generate(count=300, seed=1):
    if count < 1:
        raise ValueError("Scenario count must be positive")
    rng = random.Random(seed)
    rows = []
    for i in range(count):
        start = TODAY + timedelta(days=30 + rng.randrange(180))
        request = TripRequest.model_validate(
            {
                "origin": "Bengaluru",
                "destination": CITIES[i % 8],
                "start_date": start,
                "end_date": start + timedelta(days=rng.randint(2, 10)),
                "travelers": rng.randint(1, 4),
                "budget_minor": 1,
                "currency": "INR",
                "preferences": {
                    "pace": ("relaxed", "balanced", "packed")[i % 3],
                    "priority_category": ("flights", "stay", "activities")[(i // 3) % 3],
                    "interests": rng.choice(
                        [
                            ["beaches", "food"],
                            ["culture"],
                            ["nature", "food"],
                            ["shopping", "adventure"],
                        ]
                    ),
                },
            },
            context={"today": TODAY},
        )
        floor = minimum_total(request, providers())
        tier_index = i % len(TIERS)
        ratio = [
            rng.randint(60, 99),
            rng.randint(100, 110),
            rng.randint(120, 150),
            200,
            400,
            rng.randint(100, 103),
            100,
        ][tier_index]
        request = request.model_copy(update={"budget_minor": max(1, floor * ratio // 100)})
        rows.append(
            {
                "id": f"eval-{seed}-{i:04}",
                "tier": TIERS[tier_index],
                "floor": floor,
                "request": request.model_dump(mode="json"),
            }
        )
    return rows
