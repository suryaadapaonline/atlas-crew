"""Deterministic post-selection itinerary sequencer (ADR-001)."""

import math
from datetime import timedelta

from app.schemas.candidates import ActivityCandidate, FlightCandidate, StayCandidate
from app.schemas.plan import ActivityItem, DayPlan
from app.schemas.trip_request import Pace, TripRequest
from app.services.timezones import timezone_name_for_city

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


def minimum_activity_counts(
    request: TripRequest,
    candidates: list[ActivityCandidate] | None = None,
    selected_flight: FlightCandidate | None = None,
) -> dict[int, int]:
    """Return best-effort minimum activity counts, allowing tight flight windows."""
    if request.days == 1:
        required = {1: 1}
    else:
        required = {day: 2 for day in range(2, request.days)}
        required[1] = 1
        required[request.days] = 1

    if selected_flight is None or not candidates:
        return required

    day1_start = 9 * 60
    arrival = selected_flight.arrival_at or (
        selected_flight.depart_at + timedelta(minutes=selected_flight.duration_minutes)
    )
    arrival_with_transfer = arrival + timedelta(minutes=60)
    if arrival_with_transfer.date() == request.start_date:
        day1_start = max(
            day1_start,
            arrival_with_transfer.hour * 60 + arrival_with_transfer.minute,
        )

    last_day_end = 21 * 60
    if (cutoff := selected_flight.return_at - timedelta(minutes=150)).date() == request.end_date:
        last_day_end = max(8 * 60, cutoff.hour * 60 + cutoff.minute)

    def any_candidate_fits(day_index: int) -> bool:
        start_cursor = day1_start if day_index == 1 else 9 * 60
        end_limit = last_day_end if day_index == request.days else 22 * 60 + 30
        for candidate in candidates:
            slot = _slot_for_candidate(candidate, 0)
            start = max(start_cursor, SLOT_DEFAULT_START_MINUTES[slot])
            if start + candidate.duration_minutes <= end_limit:
                return True
        return False

    if required.get(1) and not any_candidate_fits(1):
        required[1] = 0
    if request.days > 1 and required.get(request.days) and not any_candidate_fits(request.days):
        required[request.days] = 0
    return required


def sequence_itinerary(
    request: TripRequest,
    selected_activities: list[ActivityCandidate],
    selected_stay: StayCandidate | None,
    selected_flight: FlightCandidate | None,
    available_activities: list[ActivityCandidate] | None = None,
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
        arrival_dt = selected_flight.arrival_at or (
            selected_flight.depart_at + timedelta(minutes=selected_flight.duration_minutes)
        )
        arrival_dt += timedelta(minutes=60)
        if arrival_dt.date() == request.start_date:
            day1_earliest_min = max(day1_earliest_min, arrival_dt.hour * 60 + arrival_dt.minute)

    # Final day departure cutoff: return_at - 150m airport buffer.
    last_day_cutoff_min = 21 * 60
    if selected_flight is not None:
        cutoff_dt = selected_flight.return_at - timedelta(minutes=150)
        if cutoff_dt.date() == request.end_date:
            last_day_cutoff_min = max(8 * 60, cutoff_dt.hour * 60 + cutoff_dt.minute)

    remaining = list(selected_activities)
    day_candidates_by_index: dict[int, list[ActivityCandidate]] = {
        day_index: [] for day_index in range(1, request.days + 1)
    }

    def allowed_count(day_idx: int) -> int:
        is_first = day_idx == 1
        is_last = day_idx == request.days
        cap = max_per_day
        if is_first and day1_earliest_min >= 13 * 60:
            cap = max(1, max_per_day - 1)
        if is_last and last_day_cutoff_min <= 14 * 60:
            cap = max(1, max_per_day - 1)
        return cap

    required_counts = minimum_activity_counts(
        request,
        available_activities if available_activities is not None else selected_activities,
        selected_flight,
    )

    def fill_day(day_idx: int, target_count: int) -> None:
        chosen = day_candidates_by_index[day_idx]
        is_first = day_idx == 1
        is_last = day_idx == request.days
        cursor_min = day1_earliest_min if is_first else 9 * 60
        for idx, existing in enumerate(chosen):
            slot = _slot_for_candidate(existing, idx)
            cursor_min = max(cursor_min, SLOT_DEFAULT_START_MINUTES[slot])
            cursor_min += existing.duration_minutes + 30

        while remaining and len(chosen) < target_count:
            cur_lat = chosen[-1].lat if chosen else anchor_lat
            cur_lon = chosen[-1].lon if chosen else anchor_lon
            ordered = sorted(
                remaining,
                key=lambda c: (
                    SLOT_DEFAULT_START_MINUTES[_slot_for_candidate(c, len(chosen))]
                    if target_count <= required_counts.get(day_idx, 0) else 0,
                    haversine_km(cur_lat, cur_lon, c.lat, c.lon) if selected_stay else 0.0,
                ),
            )
            picked: ActivityCandidate | None = None
            for candidate in ordered:
                slot = _slot_for_candidate(candidate, len(chosen))
                proposed_start = max(cursor_min, SLOT_DEFAULT_START_MINUTES[slot])
                proposed_end = proposed_start + candidate.duration_minutes
                if is_last and proposed_end > last_day_cutoff_min:
                    continue
                if proposed_end > 22 * 60 + 30:
                    continue
                picked = candidate
                break
            if picked is None:
                break
            remaining.remove(picked)
            chosen.append(picked)
            slot = _slot_for_candidate(picked, len(chosen) - 1)
            cursor_min = max(cursor_min, SLOT_DEFAULT_START_MINUTES[slot])
            cursor_min += picked.duration_minutes + 30

    # Reserve candidates for every day's minimum before filling extra slots.
    for day_idx in range(1, request.days + 1):
        fill_day(day_idx, min(required_counts.get(day_idx, 0), allowed_count(day_idx)))
    for day_idx in range(1, request.days + 1):
        fill_day(day_idx, allowed_count(day_idx))

    day_plans: list[DayPlan] = []

    for day_idx in range(1, request.days + 1):
        current_date = request.start_date + timedelta(days=day_idx - 1)
        is_first = day_idx == 1
        is_last = day_idx == request.days

        day_candidates = day_candidates_by_index[day_idx]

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
                    source=cand.source,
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
                timezone=timezone_name_for_city(
                    request.destination, fallback_city=request.origin
                ),
                theme=theme,
                items=items,
                day_cost_minor=sum(item.cost_minor for item in items),
            )
        )

    return day_plans
