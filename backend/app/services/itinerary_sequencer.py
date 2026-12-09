"""Deterministic post-selection itinerary sequencer (ADR-001)."""

import math
from datetime import timedelta

from app.schemas.candidates import ActivityCandidate, FlightCandidate, StayCandidate
from app.schemas.plan import ActivityItem, DayPlan
from app.schemas.trip_request import Pace, TripRequest

PACE_MAX_ITEMS_PER_DAY: dict[Pace, int] = {
    "relaxed": 2,
    "balanced": 3,
    "packed": 4,
}

SLOT_DEFAULT_START_MINUTES: dict[str, int] = {
    "morning": 9 * 60 + 30,
    "afternoon": 14 * 60,
    "evening": 18 * 60 + 30,
}


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance between two coordinates in kilometers."""
    r = 6371.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lam = math.radians(lon2 - lon1)
    a = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lam / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def _format_minutes(total_minutes: int) -> str:
    clamped = max(0, min(total_minutes, 23 * 60 + 59))
    hours, mins = divmod(clamped, 60)
    return f"{hours:02d}:{mins:02d}"


def _slot_for_candidate(candidate: ActivityCandidate, index_in_day: int) -> str:
    if candidate.best_time_of_day != "any":
        return candidate.best_time_of_day
    slots = ("morning", "afternoon", "evening")
    return slots[min(index_in_day, len(slots) - 1)]


def sequence_itinerary(
    request: TripRequest,
    selected_activities: list[ActivityCandidate],
    selected_stay: StayCandidate | None,
    selected_flight: FlightCandidate | None,
) -> list[DayPlan]:
    """
    Re-sequence chosen activities across trip days around stay coordinates and flight times.

    - Day 1 clips morning activities if outbound flight arrives after 11:30 local time.
    - Final day clips evening (and late afternoon) activities based on return departure time.
    - Within each day, orders candidates via nearest-neighbor proximity from the stay.
    """
    anchor_lat = selected_stay.lat if selected_stay else 0.0
    anchor_lon = selected_stay.lon if selected_stay else 0.0
    max_per_day = PACE_MAX_ITEMS_PER_DAY[request.preferences.pace]

    # Day 1 arrival estimate: depart_at + flight duration + 60m transfer.
    day1_earliest_min = 9 * 60
    if selected_flight is not None:
        arrival_dt = selected_flight.depart_at + timedelta(
            minutes=selected_flight.duration_minutes + 60
        )
        if arrival_dt.date() == request.start_date:
            day1_earliest_min = max(day1_earliest_min, arrival_dt.hour * 60 + arrival_dt.minute)

    # Final day departure cutoff: return_at - 150m airport buffer.
    last_day_cutoff_min = 21 * 60
    if selected_flight is not None:
        cutoff_dt = selected_flight.return_at - timedelta(minutes=150)
        if cutoff_dt.date() == request.end_date:
            last_day_cutoff_min = max(8 * 60, cutoff_dt.hour * 60 + cutoff_dt.minute)

    remaining = list(selected_activities)
    day_plans: list[DayPlan] = []

    for day_idx in range(1, request.days + 1):
        current_date = request.start_date + timedelta(days=day_idx - 1)
        is_first = day_idx == 1
        is_last = day_idx == request.days

        allowed_cap = max_per_day
        if is_first and day1_earliest_min >= 13 * 60:
            allowed_cap = max(1, max_per_day - 1)
        if is_last and last_day_cutoff_min <= 14 * 60:
            allowed_cap = max(1, max_per_day - 1)

        day_candidates: list[ActivityCandidate] = []
        cur_lat, cur_lon = anchor_lat, anchor_lon
        cursor_min = day1_earliest_min if is_first else 9 * 60

        while remaining and len(day_candidates) < allowed_cap:
            # Prefer geographically closest remaining candidate that fits the time window.
            ordered = sorted(
                remaining,
                key=lambda c: haversine_km(cur_lat, cur_lon, c.lat, c.lon)
                if selected_stay
                else 0.0,
            )
            picked: ActivityCandidate | None = None
            for cand in ordered:
                slot = _slot_for_candidate(cand, len(day_candidates))
                proposed_start = max(cursor_min, SLOT_DEFAULT_START_MINUTES[slot])
                proposed_end = proposed_start + cand.duration_minutes
                if is_last and proposed_end > last_day_cutoff_min:
                    continue
                if proposed_end > 22 * 60 + 30:
                    continue
                picked = cand
                break

            if picked is None:
                break

            remaining.remove(picked)
            day_candidates.append(picked)
            cur_lat, cur_lon = picked.lat, picked.lon
            slot = _slot_for_candidate(picked, len(day_candidates) - 1)
            start_min = max(cursor_min, SLOT_DEFAULT_START_MINUTES[slot])
            cursor_min = start_min + picked.duration_minutes + 30

        # Build scheduled ActivityItem entries in chronological order.
        items: list[ActivityItem] = []
        cursor_min = day1_earliest_min if is_first else 9 * 60
        for idx, cand in enumerate(day_candidates):
            slot = _slot_for_candidate(cand, idx)
            start_min = max(cursor_min, SLOT_DEFAULT_START_MINUTES[slot])
            end_min = start_min + cand.duration_minutes
            actual_slot = (
                "morning"
                if start_min < 12 * 60 + 30
                else ("afternoon" if start_min < 17 * 60 + 30 else "evening")
            )
            items.append(
                ActivityItem(
                    candidate_id=cand.id,
                    name=cand.name,
                    category=cand.category,
                    neighborhood=cand.neighborhood,
                    lat=cand.lat,
                    lon=cand.lon,
                    slot=actual_slot,
                    start_time=_format_minutes(start_min),
                    end_time=_format_minutes(end_min),
                    duration_minutes=cand.duration_minutes,
                    cost_minor=cand.price_minor,
                    notes=cand.description,
                )
            )
            cursor_min = end_min + 30

        theme = (
            "Arrival & Local Settling In"
            if is_first
            else ("Departure & Final Stroll" if is_last else f"Exploring {request.destination}")
        )
        day_plans.append(
            DayPlan(
                day_index=day_idx,
                date=current_date,
                theme=theme,
                items=items,
                day_cost_minor=sum(item.cost_minor for item in items),
            )
        )

    return day_plans
