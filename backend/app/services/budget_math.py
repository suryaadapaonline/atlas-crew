"""Pure deterministic budget feasibility, allocation, auditing, and revision guards."""

from app.schemas.candidates import ActivityCandidate
from app.schemas.plan import (
    BudgetReport,
    CategoryAllocation,
    CategoryName,
    FeasibilityResult,
    OptimizerAdvice,
    RevisionInstruction,
)
from app.schemas.trip_request import CurrencyCode, PriorityCategory, TripRequest
from app.services.itinerary_sequencer import minimum_activity_counts
from app.services.money import convert_minor, format_money, major_to_minor

# Baseline per-person per-day local transit + modest meal reserve in USD minor units ($18/day).
BASE_DAILY_LIVING_USD_MINOR = 1800

DEFAULT_ESCALATION_ORDER: tuple[CategoryName, ...] = ("activities", "stay", "flights")


def minimum_activity_floor_minor(
    request: TripRequest,
    candidates: list[ActivityCandidate],
) -> int:
    """Return the least cost of satisfying best-effort daily activity counts."""
    required = sum(minimum_activity_counts(request, candidates).values())
    return sum(candidate.price_minor for candidate in sorted(candidates, key=lambda c: c.price_minor)[:required])


def compute_daily_living_floor(days: int, travelers: int, currency: CurrencyCode) -> int:
    """Compute deterministic minimum daily local transit & basic meal reserve."""
    per_person_day = convert_minor(BASE_DAILY_LIVING_USD_MINOR, "USD", currency)
    return per_person_day * days * travelers


def evaluate_feasibility(
    request: TripRequest,
    min_flight_minor: int,
    min_stay_minor: int,
    min_activity_minor: int = 0,
    daily_living_floor_minor: int | None = None,
) -> FeasibilityResult:
    """Run pre-LLM feasibility probe against cheapest available candidate floors."""
    living_floor = (
        daily_living_floor_minor
        if daily_living_floor_minor is not None
        else compute_daily_living_floor(request.days, request.travelers, request.currency)
    )
    # Activity counts are a quality target, not a reason to reject an otherwise
    # viable trip. Keep their floor for allocation while feasibility checks the
    # essential flight, stay, and living costs.
    floor_cost = min_flight_minor + min_stay_minor + living_floor
    activity_target_floor = floor_cost + min_activity_minor
    shortfall = max(0, floor_cost - request.budget_minor)
    feasible = shortfall == 0

    tight_budget = False
    if feasible and request.budget_minor > 0:
        headroom = request.budget_minor - floor_cost
        tight_budget = (
            headroom <= (request.budget_minor * 12) // 100
            or activity_target_floor > request.budget_minor
        )

    suggestions: list[str] = []
    if not feasible:
        suggestions.append(
            f"Increase budget by at least {format_money(shortfall, request.currency)} "
            f"(minimum estimated trip floor is {format_money(floor_cost, request.currency)})."
        )
        if request.nights > 2:
            nightly_floor = min_stay_minor // request.nights
            per_day_living = living_floor // request.days
            saving_per_night = nightly_floor + per_day_living
            if saving_per_night > 0:
                nights_to_cut = min(
                    request.nights - 1,
                    (shortfall + saving_per_night - 1) // saving_per_night,
                )
                suggestions.append(
                    f"Shorten the trip by {nights_to_cut} night(s) to reduce stay and daily living costs."
                )
        suggestions.append(
            f"Consider flexible dates or an alternate origin/destination near {request.destination}."
        )
    elif tight_budget:
        suggestions.append(
            "Budget is close to the minimum floor; agents will prioritize low-cost and free options."
        )
        if activity_target_floor > request.budget_minor:
            suggestions.append(
                "The budget may not cover the requested daily activity minimum; the plan will include fewer activities and a warning if needed."
            )

    return FeasibilityResult(
        feasible=feasible,
        floor_cost_minor=floor_cost,
        min_flight_minor=min_flight_minor,
        min_stay_minor=min_stay_minor,
        min_activity_minor=min_activity_minor,
        min_daily_living_minor=living_floor,
        shortfall_minor=shortfall,
        tight_budget=tight_budget,
        suggestions=suggestions,
    )


def compute_initial_allocation(
    budget_minor: int,
    feasibility: FeasibilityResult,
    nights: int,
    priority_category: PriorityCategory | None = None,
    proposed_weights: tuple[int, int, int] | None = None,
) -> CategoryAllocation:
    """Allocate initial ceilings (clamped to floors) out of spendable budget."""
    living_floor = feasibility.min_daily_living_minor
    spendable = max(0, budget_minor - living_floor)

    if (
        proposed_weights is not None
        and sum(proposed_weights) == 100
        and all(w >= 5 for w in proposed_weights)
    ):
        weights: dict[CategoryName, int] = {
            "flights": proposed_weights[0],
            "stay": proposed_weights[1],
            "activities": proposed_weights[2],
        }
    else:
        weights = {
            "flights": 40,
            "stay": 35,
            "activities": 25,
        }
        # Longer trips shift more share toward lodging; short trips toward flights.
        if nights >= 6:
            weights["flights"] -= 5
            weights["stay"] += 5
        elif nights <= 2:
            weights["flights"] += 5
            weights["activities"] -= 5

        if priority_category is not None:
            for cat in weights:
                if cat == priority_category:
                    weights[cat] += 6
                else:
                    weights[cat] -= 3

    floors: dict[CategoryName, int] = {
        "flights": feasibility.min_flight_minor,
        "stay": feasibility.min_stay_minor,
        "activities": feasibility.min_activity_minor,
    }
    floor_sum = sum(floors.values())
    if spendable <= floor_sum:
        activity_ceiling = max(0, spendable - floors["flights"] - floors["stay"])
        return CategoryAllocation(
            flights_minor=floors["flights"],
            stay_minor=floors["stay"],
            activities_minor=min(floors["activities"], activity_ceiling),
            daily_living_floor_minor=living_floor,
        )

    extra_pool = spendable - floor_sum
    # Distribute extra headroom proportionally by weights while guaranteeing floors.
    flights_ce = floors["flights"] + (extra_pool * weights["flights"]) // 100
    stay_ce = floors["stay"] + (extra_pool * weights["stay"]) // 100
    activities_ce = spendable - flights_ce - stay_ce

    return CategoryAllocation(
        flights_minor=flights_ce,
        stay_minor=stay_ce,
        activities_minor=activities_ce,
        daily_living_floor_minor=living_floor,
    )


def compute_budget_report(
    request: TripRequest,
    allocation: CategoryAllocation,
    flights_minor: int,
    stay_minor: int,
    activities_minor: int,
    daily_living_minor: int | None = None,
) -> BudgetReport:
    """Compute exact total cost, overrun, and per-category slack in minor units."""
    living = (
        daily_living_minor
        if daily_living_minor is not None
        else allocation.daily_living_floor_minor
    )
    total = flights_minor + stay_minor + activities_minor + living
    overrun = max(0, total - request.budget_minor)
    remaining = max(0, request.budget_minor - total)
    slack: dict[CategoryName, int] = {
        "flights": allocation.flights_minor - flights_minor,
        "stay": allocation.stay_minor - stay_minor,
        "activities": allocation.activities_minor - activities_minor,
    }

    return BudgetReport(
        currency=request.currency,
        flights_minor=flights_minor,
        stay_minor=stay_minor,
        activities_minor=activities_minor,
        daily_living_minor=living,
        total_minor=total,
        budget_minor=request.budget_minor,
        overrun_minor=overrun,
        remaining_minor=remaining,
        within_budget=total <= request.budget_minor,
        per_category_slack=slack,
    )


def _escalation_order(priority_category: PriorityCategory | None) -> list[CategoryName]:
    order = list(DEFAULT_ESCALATION_ORDER)
    if priority_category and priority_category in order:
        order.remove(priority_category)
        order.append(priority_category)
    return order


def _is_valid_advice(
    advice: OptimizerAdvice,
    report: BudgetReport,
    feasibility: FeasibilityResult,
) -> bool:
    ceilings = advice.recommended_ceilings
    if ceilings.daily_living_floor_minor != feasibility.min_daily_living_minor:
        return False
    if ceilings.total_minor > report.budget_minor:
        return False
    if ceilings.flights_minor < feasibility.min_flight_minor:
        return False
    if ceilings.stay_minor < feasibility.min_stay_minor:
        return False
    return ceilings.activities_minor >= feasibility.min_activity_minor


def validate_or_rebalance_ceilings(
    advice: OptimizerAdvice | None,
    report: BudgetReport,
    current_allocation: CategoryAllocation,
    feasibility: FeasibilityResult,
    priority_category: PriorityCategory | None = None,
    avoid_ids_by_category: dict[CategoryName, list[str]] | None = None,
) -> tuple[CategoryAllocation, list[RevisionInstruction], bool]:
    """
    Validate LLM optimizer advice against budget & floors.

    If advice is absent or violates invariants, deterministically rebalance ceilings
    following the escalation order (activities -> stay -> flights, protecting priority_category).
    Returns (new_allocation, targeted_revision_instructions, used_fallback_rule).
    """
    current_spend: dict[CategoryName, int] = {
        "flights": report.flights_minor,
        "stay": report.stay_minor,
        "activities": report.activities_minor,
    }
    floors: dict[CategoryName, int] = {
        "flights": feasibility.min_flight_minor,
        "stay": feasibility.min_stay_minor,
        "activities": feasibility.min_activity_minor,
    }

    used_fallback = False
    if advice is not None and _is_valid_advice(advice, report, feasibility):
        new_alloc = advice.recommended_ceilings
        rationale_by_cat = {s.category: s.rationale for s in advice.suggestions}
    else:
        used_fallback = True
        rationale_by_cat = {}
        # Start from actual current spend, then shave overrun along escalation order down to floors.
        target_spendable = max(0, report.budget_minor - feasibility.min_daily_living_minor)
        proposed: dict[CategoryName, int] = dict(current_spend)
        over = sum(proposed.values()) - target_spendable

        for cat in _escalation_order(priority_category):
            if over <= 0:
                break
            reducible = max(0, proposed[cat] - floors[cat])
            cut = min(reducible, over)
            proposed[cat] -= cut
            over -= cut

        # Also clamp to at least floor even if total remains tight.
        for cat, val in proposed.items():
            proposed[cat] = max(floors[cat], val)

        new_alloc = CategoryAllocation(
            flights_minor=proposed["flights"],
            stay_minor=proposed["stay"],
            activities_minor=proposed["activities"],
            daily_living_floor_minor=feasibility.min_daily_living_minor,
        )

    new_ceilings: dict[CategoryName, int] = {
        "flights": new_alloc.flights_minor,
        "stay": new_alloc.stay_minor,
        "activities": new_alloc.activities_minor,
    }

    instructions: list[RevisionInstruction] = []
    avoid_map = avoid_ids_by_category or {}
    for cat in ("flights", "stay", "activities"):
        # Only re-run categories whose current spend exceeds the newly assigned ceiling.
        if current_spend[cat] > new_ceilings[cat]:
            delta = current_spend[cat] - new_ceilings[cat]
            reason = rationale_by_cat.get(
                cat,
                f"Reduce {cat} spend by at least {format_money(delta, report.currency)} "
                f"to fit ceiling {format_money(new_ceilings[cat], report.currency)}.",
            )
            instructions.append(
                RevisionInstruction(
                    category=cat,
                    new_ceiling_minor=new_ceilings[cat],
                    reason=reason,
                    keep_if_still_valid=False,
                    avoid_ids=avoid_map.get(cat, []),
                )
            )

    return new_alloc, instructions, used_fallback


def major_budget_to_minor(amount_major: int, currency: CurrencyCode) -> int:
    """Convenience helper for integer major-unit test inputs."""
    return major_to_minor(amount_major, currency)
