"""Deterministic, scripted FakeLLM for Milestone 2/3 offline runs and tests."""

from app.llm.client import (
    ActivitySelection,
    AllocationWeights,
    DayActivitySelection,
    FlightSelection,
    StaySelection,
)
from app.schemas.candidates import ActivityCandidate, FlightCandidate, StayCandidate
from app.schemas.events import LLMMetrics
from app.schemas.plan import (
    BudgetReport,
    CategoryAllocation,
    CategoryName,
    FeasibilityResult,
    OptimizerAdvice,
    RevisionRecord,
    RevisionSuggestion,
    TripStatus,
)
from app.schemas.trip_request import TripRequest
from app.services.budget_math import DEFAULT_ESCALATION_ORDER
from app.services.itinerary_sequencer import PACE_MAX_ITEMS_PER_DAY
from app.services.money import format_money


class FakeLLM:
    """
    Deterministic LLM implementation with optional scripted overrides for tests.

    Selection rule: pick the highest-ranked candidate within ceiling; if none fit,
    pick the cheapest candidate (the caller flags exceeds_ceiling=True).
    """

    def __init__(
        self,
        *,
        forced_flight_id: str | None = None,
        forced_stay_id: str | None = None,
        forced_activity_ids: list[str] | None = None,
        scripted_advice: OptimizerAdvice | None = None,
        scripted_weights: AllocationWeights | None = None,
    ) -> None:
        self.forced_flight_id = forced_flight_id
        self.forced_stay_id = forced_stay_id
        self.forced_activity_ids = forced_activity_ids
        self.scripted_advice = scripted_advice
        self.scripted_weights = scripted_weights
        self._metrics: list[LLMMetrics] = []

    def get_metrics(self) -> list[LLMMetrics]:
        return list(self._metrics)

    def _record_fake_metric(self, prompt_version: str) -> None:
        self._metrics.append(
            LLMMetrics(
                tokens_in=0,
                tokens_out=0,
                latency_ms=0,
                model="fake-llm",
                prompt_version=prompt_version,
            )
        )

    def propose_allocation_weights(
        self,
        request: TripRequest,
        feasibility: FeasibilityResult,
    ) -> AllocationWeights:
        self._record_fake_metric("fake.manager_plan.v1")
        if self.scripted_weights is not None:
            return self.scripted_weights
        return AllocationWeights(
            flights_pct=40,
            stay_pct=35,
            activities_pct=25,
            rationale="Standard 40/35/25 baseline split.",
        )

    def select_flight(
        self,
        request: TripRequest,
        candidates: list[FlightCandidate],
        ceiling_minor: int,
        avoid_ids: list[str] | None = None,
    ) -> FlightSelection:
        self._record_fake_metric("fake.flight.v1")
        if self.forced_flight_id is not None:
            return FlightSelection(
                ranked_ids=[self.forced_flight_id],
                rationale="Scripted test selection.",
            )

        avoid = set(avoid_ids or [])
        pool = [c for c in candidates if c.id not in avoid] or list(candidates)
        within = [c for c in pool if c.price_minor <= ceiling_minor]

        if within:
            ranked = sorted(
                within,
                key=lambda c: (c.stops, -int(c.is_refundable), c.duration_minutes, -c.price_minor),
            )
            chosen = ranked[0]
            return FlightSelection(
                ranked_ids=[c.id for c in ranked],
                rationale=(
                    f"Selected {chosen.airline} ({chosen.flight_number}, {chosen.stops} stop(s)) "
                    f"within ceiling {format_money(ceiling_minor, request.currency)}."
                ),
            )

        by_price = sorted(pool, key=lambda c: c.price_minor)
        cheapest = by_price[0]
        return FlightSelection(
            ranked_ids=[c.id for c in by_price],
            rationale=(
                f"No flight fits ceiling {format_money(ceiling_minor, request.currency)}; "
                f"picked cheapest option {cheapest.airline} at "
                f"{format_money(cheapest.price_minor, request.currency)}."
            ),
        )

    def select_stay(
        self,
        request: TripRequest,
        candidates: list[StayCandidate],
        ceiling_minor: int,
        avoid_ids: list[str] | None = None,
    ) -> StaySelection:
        self._record_fake_metric("fake.stay.v1")
        if self.forced_stay_id is not None:
            return StaySelection(
                ranked_ids=[self.forced_stay_id],
                rationale="Scripted test selection.",
            )

        avoid = set(avoid_ids or [])
        pool = [c for c in candidates if c.id not in avoid] or list(candidates)
        within = [c for c in pool if c.total_price_minor <= ceiling_minor]
        pref_type = request.preferences.stay_type

        if within:
            ranked = sorted(
                within,
                key=lambda c: (
                    0 if (pref_type == "any" or c.stay_type == pref_type) else 1,
                    -c.rating,
                    -c.total_price_minor,
                ),
            )
            chosen = ranked[0]
            return StaySelection(
                ranked_ids=[c.id for c in ranked],
                rationale=(
                    f"Selected {chosen.name} in {chosen.neighborhood} ({chosen.rating}★) "
                    f"within ceiling {format_money(ceiling_minor, request.currency)}."
                ),
            )

        by_price = sorted(pool, key=lambda c: c.total_price_minor)
        cheapest = by_price[0]
        return StaySelection(
            ranked_ids=[c.id for c in by_price],
            rationale=(
                f"No stay fits ceiling {format_money(ceiling_minor, request.currency)}; "
                f"picked cheapest option {cheapest.name} at "
                f"{format_money(cheapest.total_price_minor, request.currency)}."
            ),
        )

    def curate_activities(
        self,
        request: TripRequest,
        candidates: list[ActivityCandidate],
        ceiling_minor: int,
        avoid_ids: list[str] | None = None,
        repair_feedback: str | None = None,
    ) -> ActivitySelection:
        self._record_fake_metric("fake.activity.v1")
        if self.forced_activity_ids is not None:
            return ActivitySelection(
                day_plans=[
                    DayActivitySelection(day_index=1, candidate_ids=list(self.forced_activity_ids))
                ],
                rationale="Scripted test selection.",
            )

        avoid = set(avoid_ids or [])
        pool = [c for c in candidates if c.id not in avoid] or list(candidates)
        interests = set(request.preferences.interests)
        per_day_cap = PACE_MAX_ITEMS_PER_DAY[request.preferences.pace]
        target_count = min(len(pool), request.days * per_day_cap)

        ranked = sorted(
            pool,
            key=lambda c: (
                0 if c.category.casefold() in interests else 1,
                c.price_minor == 0,
                -c.price_minor,
                c.id,
            ),
        )

        chosen_ids: list[str] = []
        spent = 0
        for cand in ranked:
            if len(chosen_ids) >= target_count:
                break
            if spent + cand.price_minor <= ceiling_minor:
                chosen_ids.append(cand.id)
                spent += cand.price_minor

        if len(chosen_ids) < target_count:
            for cand in sorted(pool, key=lambda c: c.price_minor):
                if len(chosen_ids) >= target_count:
                    break
                if cand.id not in chosen_ids and spent + cand.price_minor <= ceiling_minor:
                    chosen_ids.append(cand.id)
                    spent += cand.price_minor

        if not chosen_ids and pool:
            cheapest = min(pool, key=lambda c: c.price_minor)
            chosen_ids = [cheapest.id]

        day_plans: list[DayActivitySelection] = []
        for idx, cid in enumerate(chosen_ids):
            day_idx = (idx // per_day_cap) + 1
            if not day_plans or day_plans[-1].day_index != day_idx:
                day_plans.append(DayActivitySelection(day_index=day_idx, candidate_ids=[]))
            day_plans[-1].candidate_ids.append(cid)

        return ActivitySelection(
            day_plans=day_plans,
            rationale=(
                f"Curated {len(chosen_ids)} activities matching {sorted(interests)} "
                f"totaling {format_money(spent, request.currency)} against ceiling "
                f"{format_money(ceiling_minor, request.currency)}."
            ),
        )

    def advise_budget_revision(
        self,
        request: TripRequest,
        report: BudgetReport,
        allocation: CategoryAllocation,
        feasibility: FeasibilityResult,
        revision_no: int,
    ) -> OptimizerAdvice:
        self._record_fake_metric("fake.optimizer.v1")
        if self.scripted_advice is not None:
            return self.scripted_advice

        order: list[CategoryName] = list(DEFAULT_ESCALATION_ORDER)
        prio = request.preferences.priority_category
        if prio and prio in order:
            order.remove(prio)
            order.append(prio)

        spend: dict[CategoryName, int] = {
            "flights": report.flights_minor,
            "stay": report.stay_minor,
            "activities": report.activities_minor,
        }
        floors: dict[CategoryName, int] = {
            "flights": feasibility.min_flight_minor,
            "stay": feasibility.min_stay_minor,
            "activities": feasibility.min_activity_minor,
        }

        target_spendable = max(0, report.budget_minor - feasibility.min_daily_living_minor)
        proposed = dict(spend)
        remaining_cut = max(0, sum(proposed.values()) - target_spendable)
        suggestions: list[RevisionSuggestion] = []

        for cat in order:
            if remaining_cut <= 0:
                break
            reducible = max(0, proposed[cat] - floors[cat])
            if reducible == 0:
                continue
            cut = min(reducible, remaining_cut)
            proposed[cat] -= cut
            remaining_cut -= cut
            suggestions.append(
                RevisionSuggestion(
                    category=cat,
                    action=f"Target {cat} <= {format_money(proposed[cat], request.currency)}",
                    estimated_saving_minor=cut,
                    rationale=f"Round {revision_no}: reduce {cat} by {format_money(cut, request.currency)}.",
                )
            )

        return OptimizerAdvice(
            overrun_minor=report.overrun_minor,
            suggestions=suggestions,
            recommended_ceilings=CategoryAllocation(
                flights_minor=proposed["flights"],
                stay_minor=proposed["stay"],
                activities_minor=proposed["activities"],
                daily_living_floor_minor=feasibility.min_daily_living_minor,
            ),
        )

    def summarize_plan(
        self,
        request: TripRequest,
        status: TripStatus,
        selected_flight: FlightCandidate | None,
        selected_stay: StayCandidate | None,
        budget_report: BudgetReport | None,
        revision_history: list[RevisionRecord],
    ) -> str:
        self._record_fake_metric("fake.manager_finalize.v1")
        return build_template_summary(
            request=request,
            status=status,
            selected_flight=selected_flight,
            selected_stay=selected_stay,
            budget_report=budget_report,
            revision_history=revision_history,
        )


def build_template_summary(
    *,
    request: TripRequest,
    status: TripStatus,
    selected_flight: FlightCandidate | None,
    selected_stay: StayCandidate | None,
    budget_report: BudgetReport | None,
    revision_history: list[RevisionRecord],
) -> str:
    """Deterministic fallback summary guaranteed to contain only verified amounts."""
    total_str = (
        format_money(budget_report.total_minor, request.currency)
        if budget_report
        else "N/A"
    )
    budget_str = format_money(request.budget_minor, request.currency)
    flight_str = (
        f"{selected_flight.airline} ({selected_flight.flight_number})"
        if selected_flight
        else "unavailable"
    )
    stay_str = (
        f"{selected_stay.name} in {selected_stay.neighborhood}"
        if selected_stay
        else "unavailable"
    )
    return (
        f"{request.nights}-night trip from {request.origin} to {request.destination} "
        f"for {request.travelers} traveler(s). Status: {status}. "
        f"Flight: {flight_str}. Stay: {stay_str}. "
        f"Total: {total_str} vs budget {budget_str} across {len(revision_history)} revision(s)."
    )
