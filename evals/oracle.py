"""Exhaustive candidate oracle, independent of probe, budget math and sequencer.

Enumerates every flight/stay pair and every activity subset. A memoized exact
cover search tries daily subsets; their orders are exhaustively permuted.
No heuristic cutoff or timeout is used. Activities are optional for essential
feasibility, matching ADR-016. Quality targets are checked separately.
"""

from bisect import bisect_right
from datetime import datetime, time, timedelta
from functools import cache, lru_cache
from itertools import combinations, permutations, product


def living_reserve(request):
    # Independent implementation of the documented USD 18/person/day contract.
    daily_minor = {"INR": 153000, "USD": 1800, "EUR": 1656, "GBP": 1422, "JPY": 2736}
    return daily_minor[request.currency] * request.days * request.travelers


def candidate_sets(request, bundle):
    return (
        bundle.flights.search_flights(request, allow_layovers=True),
        bundle.stays.search_stays(request, widen_area=True),
        bundle.places.search_activities(request),
    )


def minimum_total(request, bundle):
    flights, stays, _ = candidate_sets(request, bundle)
    totals = [
        f.price_minor + s.total_price_minor + living_reserve(request)
        for f, s in product(flights, stays)
    ]
    return min(totals) if totals else None


def windows(request, flight):
    result = []
    for day in range(request.days):
        date = request.start_date + timedelta(days=day)
        start = datetime.combine(date, time(9))
        end = datetime.combine(date, time(22, 30))
        arrival = flight.arrival_at
        if arrival is None:
            raise ValueError("Oracle requires explicit mock arrival local time")
        start = max(start, arrival + timedelta(hours=1))
        end = min(end, flight.return_at - timedelta(minutes=150))
        midnight = datetime.combine(date, time())
        result.append(
            (
                int((start - midnight).total_seconds()) // 60,
                int((end - midnight).total_seconds()) // 60,
            )
        )
    return tuple(result)


@lru_cache(maxsize=128)
def scheduler(specs, day_windows, pace):
    cap = {"relaxed": 2, "balanced": 3, "packed": 4}[pace]
    starts = {"morning": 570, "afternoon": 840, "evening": 1110}
    patterns = []
    targets = []
    for day, (start, end) in enumerate(day_windows):
        day_cap = cap
        if (day == 0 and start >= 780) or (day == len(day_windows) - 1 and end <= 840):
            day_cap = max(1, cap - 1)
        valid = {0}
        for size in range(1, day_cap + 1):
            for indices in combinations(range(len(specs)), size):
                for ordering in permutations(indices):
                    cursor = start
                    for position, index in enumerate(ordering):
                        slot, duration = specs[index]
                        release = (
                            starts[slot] if slot != "any" else (570, 840, 1110, 1110)[position]
                        )
                        cursor = max(cursor, release) + duration
                        if cursor > end:
                            break
                        cursor += 30
                    else:
                        valid.add(sum(1 << i for i in indices))
                        break
        patterns.append(valid)
        targets.append(2 if 0 < day < len(day_windows) - 1 else int(any(m for m in valid)))

    @cache
    def fit(mask, day=0, minimum=False):
        if day == len(day_windows):
            return () if mask == 0 else None
        remaining_count = mask.bit_count()
        lower = sum(targets[day:]) if minimum else 0
        if remaining_count < lower or remaining_count > cap * (len(day_windows) - day):
            return None
        indices = [i for i in range(len(specs)) if mask & (1 << i)]
        low = targets[day] if minimum else 0
        for size in range(min(cap, remaining_count), low - 1, -1):
            for indices_for_day in combinations(indices, size):
                part = sum(1 << i for i in indices_for_day)
                if part not in patterns[day]:
                    continue
                rest = fit(mask ^ part, day + 1, minimum)
                if rest is not None:
                    return (part, *rest)
        return None

    return fit, tuple(targets)


def solve(request, bundle, planner_total=None, planner_count=None, minimum_only=False):
    flights, stays, activities = candidate_sets(request, bundle)
    reserve = living_reserve(request)
    specs = tuple((a.best_time_of_day, a.duration_minutes) for a in activities)
    sums = [0] * (1 << len(activities))
    for mask in range(1, len(sums)):
        bit = mask & -mask
        sums[mask] = sums[mask ^ bit] + activities[bit.bit_length() - 1].price_minor
    by_cost = sorted(range(len(sums)), key=lambda m: (sums[m], m.bit_count(), m))
    prices = [sums[m] for m in by_cost]
    by_quality = sorted(range(len(sums)), key=lambda m: (m.bit_count(), sums[m], m), reverse=True)
    floor = min(
        (f.price_minor + s.total_price_minor + reserve for f, s in product(flights, stays)),
        default=None,
    )
    best_total = best_count = None
    min_fill_cost = None
    fill_witness = None
    has_time_feasible_fill = False
    required_min = None
    for flight in flights:
        fit, targets = scheduler(specs, windows(request, flight), request.preferences.pace)
        required = sum(targets)
        required_min = required if required_min is None else min(required_min, required)
        minimum_masks = [m for m in by_cost if m.bit_count() == required]
        fill_mask = next((m for m in minimum_masks if fit(m, minimum=True) is not None), None)
        if fill_mask is not None:
            has_time_feasible_fill = True
        for stay in stays:
            base = flight.price_minor + stay.total_price_minor + reserve
            if fill_mask is not None:
                cost = base + sums[fill_mask]
                if min_fill_cost is None or cost < min_fill_cost:
                    min_fill_cost = cost
                    fill_witness = {
                        "flight": flight.id,
                        "stay": stay.id,
                        "days": [
                            [activities[i].id for i in range(len(activities)) if part & (1 << i)]
                            for part in fit(fill_mask, minimum=True)
                        ],
                    }
            allowance = request.budget_minor - base
            if allowance < 0 or minimum_only:
                continue
            index = bisect_right(prices, allowance) - 1
            while index >= 0:
                mask = by_cost[index]
                if best_total is not None and base + sums[mask] <= best_total:
                    break
                if fit(mask) is not None:
                    best_total = base + sums[mask]
                    break
                index -= 1
            for mask in by_quality:
                if best_count is not None and mask.bit_count() <= best_count:
                    break
                if sums[mask] <= allowance and fit(mask) is not None:
                    best_count = mask.bit_count()
                    break
    reason = None
    if min_fill_cost is None or min_fill_cost > request.budget_minor:
        reason = (
            "catalog_size"
            if required_min is not None and len(activities) < required_min
            else "time_windows_or_pace"
            if not has_time_feasible_fill
            else "budget"
        )
    return {
        "floor": floor,
        "best_total": best_total,
        "best_activity_count": best_count,
        "min_fill_total": min_fill_cost,
        "fill_witness": fill_witness,
        "unavoidable_reason": reason,
        "spend_gap_minor": best_total - planner_total
        if best_total is not None and planner_total is not None
        else None,
        "activity_gap": best_count - planner_count
        if best_count is not None and planner_count is not None
        else None,
    }
