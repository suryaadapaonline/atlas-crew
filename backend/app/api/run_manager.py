"""Background graph execution and in-memory per-run event/replay management."""

import asyncio
import logging
import math
import re
import time
from collections import defaultdict, deque
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID, uuid4

from langgraph.graph.state import CompiledStateGraph

from app.api.event_bus import RunEventBus
from app.config import Settings
from app.graph.builder import build_trip_graph
from app.llm.client import LLMClient
from app.llm.errors import LLMBudgetExceededError
from app.llm.fake import FakeLLM
from app.llm.gemini import GeminiClient
from app.llm.quota import check_quota
from app.providers.registry import ProviderBundle, get_providers
from app.repositories.trips import (
    InMemoryTripRepository,
    SupabasePersistenceError,
    TripRecord,
    TripRepository,
)
from app.schemas.events import AgentEvent
from app.schemas.plan import FinalPlan
from app.schemas.trip_request import TripRequest

LLMFactory = Callable[[Settings], LLMClient]
ProviderFactory = Callable[[Settings], ProviderBundle]
GraphFactory = Callable[..., CompiledStateGraph]
logger = logging.getLogger(__name__)
GUEST_TRIP_LIMIT = 5  # Also enforced by the guest trip quota migration.

_SECRET_ASSIGNMENT = re.compile(
    r"(?i)\b(authorization|api[_-]?key|access[_-]?token|refresh[_-]?token|token|password|secret)\b"
    r"([\s\"']*[:=][\s\"']*)(?:bearer\s+)?([^\s,;\"']+)"
)
_JWT = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")
_SUPABASE_KEY = re.compile(r"\bsb_(?:secret|publishable)_[A-Za-z0-9_-]+\b")
_BEARER = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/-]+=*")


def _safe_error_text(value: object | None) -> str | None:
    if value is None:
        return None
    text = str(value)[:1000]
    text = _SECRET_ASSIGNMENT.sub(r"\1\2[REDACTED]", text)
    text = _JWT.sub("[REDACTED_JWT]", text)
    text = _BEARER.sub("Bearer [REDACTED]", text)
    return _SUPABASE_KEY.sub("[REDACTED_SUPABASE_KEY]", text)


def _stage_error(stage: str, error: Exception) -> dict[str, object | None]:
    if isinstance(error, SupabasePersistenceError):
        status_code = error.status_code
        postgres_code = _safe_error_text(error.code)
        message = _safe_error_text(error.message)
        details = _safe_error_text(error.details)
        hint = _safe_error_text(error.hint)
        error_code = postgres_code or (f"http_{status_code}" if status_code else type(error).__name__)
    else:
        status_code = getattr(getattr(error, "response", None), "status_code", None)
        postgres_code = None
        message = _safe_error_text(str(error)) or type(error).__name__
        details = None
        hint = None
        error_code = f"http_{status_code}" if status_code else type(error).__name__
    return {
        "stage": stage,
        "exception_class": type(error).__name__,
        "status_code": status_code,
        "postgres_code": postgres_code,
        "error_code": error_code,
        "message": message,
        "details": details,
        "hint": hint,
    }


def _log_stage_failure(stage: str, error: Exception) -> dict[str, object | None]:
    context = _stage_error(stage, error)
    logger.error("Trip background stage failed: %s", context)
    return context


class RunLimitError(Exception):
    """Raised when client rate or concurrent-run limits are reached."""

    def __init__(self, retry_after: int, code: str = "rate_limited") -> None:
        super().__init__(code)
        self.retry_after = max(1, retry_after)
        self.code = code


class TripRunManager:
    """Own background runs independently of SSE client connections."""

    def __init__(
        self,
        settings: Settings,
        *,
        repository: TripRepository | None = None,
        llm_factory: LLMFactory | None = None,
        providers_factory: ProviderFactory = get_providers,
        graph_factory: GraphFactory = build_trip_graph,
    ) -> None:
        self.settings = settings
        self.repository = repository or InMemoryTripRepository()
        self.llm_factory = llm_factory
        self.providers_factory = providers_factory
        self.graph_factory = graph_factory
        self.events: dict[str, RunEventBus] = {}
        self._tasks: set[asyncio.Task] = set()
        self._active_runs = 0
        self._lock = asyncio.Lock()
        self._client_requests: dict[str, deque[float]] = defaultdict(deque)
        self._finished_at: dict[str, float] = {}
        self._idempotency: dict[tuple[str, str], tuple[TripRecord, float | None]] = {}
        self._repositories: dict[str, TripRepository] = {}
        self._local_records: dict[str, TripRecord] = {}
        self._persistence_failed: set[str] = set()

    async def create_run(
        self,
        *,
        request: TripRequest,
        user_id: str,
        access_token: str,
        idempotency_key: str | None,
        client_key: str,
        is_anonymous: bool = False,
        llm_mode: Literal["fake", "gemini"] = "fake",
    ) -> tuple[TripRecord, bool]:
        """Create and schedule a run; return ``(record, was_created)``."""
        async with self._lock:
            self._evict_locked(time.monotonic())
            repository = self.repository.for_access_token(access_token)
            if idempotency_key:
                idem = (user_id, idempotency_key)
                entry = self._idempotency.get(idem)
                prior = entry[0] if entry else None
                if prior is not None:
                    return prior, False
                try:
                    persisted = await asyncio.to_thread(
                        repository.find_idempotent, user_id, idempotency_key
                    )
                except Exception as exc:
                    _log_stage_failure("find_idempotent_trip", exc)
                    raise RunLimitError(1, code="persistence_unavailable") from exc
                if persisted is not None:
                    self._idempotency[idem] = (persisted, None)
                    return persisted, False

            retry_after = self._check_rate_limit(user_id, client_key)
            if retry_after:
                raise RunLimitError(retry_after)
            if self._active_runs >= self.settings.api_max_concurrent_runs:
                raise RunLimitError(1, code="too_many_active_runs")
            if llm_mode == "gemini":
                if (
                    self.settings.llm_mode != "gemini"
                    or self.settings.gemini_disabled
                    or not self.settings.gemini_api_key.get_secret_value()
                ):
                    raise RunLimitError(1, code="gemini_disabled")
                try:
                    await asyncio.to_thread(check_quota, self.settings, user_id)
                except LLMBudgetExceededError:
                    now = datetime.now(UTC)
                    midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
                    raise RunLimitError(math.ceil((midnight - now).total_seconds()), code="gemini_limit") from None
            if is_anonymous:
                try:
                    excess = await asyncio.to_thread(
                        repository.list_for_user, user_id, offset=GUEST_TRIP_LIMIT - 1, limit=1
                    )
                except Exception as exc:
                    _log_stage_failure("check_guest_trip_limit", exc)
                    raise RunLimitError(1, code="persistence_unavailable") from exc
                if excess:
                    raise RunLimitError(1, code="guest_trip_limit")

            trip_id = uuid4().hex
            record = TripRecord(
                trip_id=trip_id,
                user_id=user_id,
                request=request,
                idempotency_key=idempotency_key,
            )
            while len(self.events) >= self.settings.api_max_stored_runs:
                finished = sorted(self._finished_at, key=self._finished_at.get)
                if not finished:
                    raise RunLimitError(1, code="too_many_active_runs")
                self._remove_run_locked(finished[0])
            requested_trip_id = record.trip_id
            try:
                await asyncio.to_thread(repository.create, record)
            except Exception as exc:
                if isinstance(exc, SupabasePersistenceError) and exc.code == "PT429":
                    raise RunLimitError(1, code="guest_trip_limit") from None
                _log_stage_failure("create_trip", exc)
                raise RunLimitError(1, code="persistence_unavailable") from exc
            if record.trip_id != requested_trip_id:
                try:
                    original = await asyncio.to_thread(repository.get, record.trip_id)
                except Exception as exc:
                    _log_stage_failure("load_idempotent_trip", exc)
                    raise RunLimitError(1, code="persistence_unavailable") from exc
                if original is None:
                    raise RunLimitError(1, code="persistence_unavailable")
                return original, False
            self._repositories[trip_id] = repository
            self._local_records[trip_id] = record
            if idempotency_key:
                self._idempotency[(user_id, idempotency_key)] = (record, None)
            self.events[trip_id] = RunEventBus(
                allow_error_diagnostics=self.settings.app_env == "development"
            )
            self._active_runs += 1
            task = asyncio.create_task(
                self._execute(record, repository, llm_mode), name=f"trip-run-{trip_id}"
            )
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
            return record, True

    def _check_rate_limit(self, user_id: str, client_key: str) -> int:
        now = time.monotonic()
        window = self.settings.api_rate_limit_window_seconds
        for key, timestamps in list(self._client_requests.items()):
            while timestamps and now - timestamps[0] >= window:
                timestamps.popleft()
            if not timestamps:
                del self._client_requests[key]
        limits = {
            f"user:{user_id}": self.settings.api_rate_limit_per_minute,
            f"ip:{client_key}": self.settings.api_ip_limit_per_minute,
        }
        waits = [
            math.ceil(window - (now - self._client_requests[key][0]))
            for key, cap in limits.items()
            if len(self._client_requests.get(key, ())) >= cap
        ]
        if waits:
            return max(waits)
        for key in limits:
            self._client_requests[key].append(now)
        return 0

    async def _execute(
        self, record: TripRecord, repository: TripRepository, llm_mode: Literal["fake", "gemini"]
    ) -> None:
        bus = self.events[record.trip_id]
        initial_state = {
            "trip_id": record.trip_id,
            "user_id": record.user_id,
            "request": record.request,
            "revision_history": [],
            "events": [],
            "errors": [],
        }
        stage = "graph_setup"
        try:
            persisted_events: list[dict] = []
            record.status = "running"
            try:
                await asyncio.to_thread(repository.update, record.trip_id, status="running")
            except Exception as exc:  # noqa: BLE001 - storage failure must not stop planning.
                _log_stage_failure("status_running", exc)
                self._persistence_failed.add(record.trip_id)
            if self.llm_factory:
                cfg = self.settings.model_copy(update={"llm_mode": llm_mode})
                llm = await asyncio.to_thread(self.llm_factory, cfg)
            elif llm_mode == "gemini":
                llm = await asyncio.to_thread(GeminiClient, self.settings, user_id=record.user_id)
            else:
                llm = FakeLLM()
            providers = await asyncio.to_thread(self.providers_factory, self.settings)
            graph: CompiledStateGraph = await asyncio.to_thread(
                self.graph_factory,
                providers=providers,
                llm=llm,
                max_revisions=self.settings.max_revisions,
                activity_slack_threshold_minor=self.settings.activity_slack_threshold_minor,
            )
            final_plan: FinalPlan | None = None
            terminal_event: AgentEvent | None = None
            stage = "graph_run"
            async for update in graph.astream(
                initial_state,
                stream_mode="updates",
                version="v1",
            ):
                if not isinstance(update, dict):
                    continue
                for node_update in update.values():
                    if not isinstance(node_update, dict):
                        continue
                    plan = node_update.get("final_plan")
                    if isinstance(plan, FinalPlan):
                        final_plan = self._sanitize_plan(plan)
                    for event in node_update.get("events", []):
                        parsed = event if isinstance(event, AgentEvent) else AgentEvent.model_validate(event)
                        if parsed.event_type == "done":
                            terminal_event = parsed
                            continue
                        published = await bus.publish(parsed)
                        persisted_events.append(
                            published.model_dump(mode="json") | {"user_id": record.user_id}
                        )

            if final_plan is None:
                raise RuntimeError("Graph completed without a final plan.")
            if isinstance(llm, GeminiClient) and llm.limit_warning:
                final_plan = self._with_warning(final_plan, llm.limit_warning)
                warning = await bus.publish(AgentEvent(
                    trip_id=record.trip_id, run_seq=0, agent="system",
                    event_type="warning", message=llm.limit_warning,
                ))
                persisted_events.append(warning.model_dump(mode="json") | {"user_id": record.user_id})
            record.status = final_plan.status
            record.final_plan = final_plan

            persistence_failures: list[dict[str, object | None]] = []
            for failed_stage, operation in (
                ("persist_final_plan", lambda: repository.persist_plan(record.trip_id, final_plan)),
                (
                    "persist_itinerary_items",
                    lambda: repository.persist_itinerary_items(record.trip_id, final_plan),
                ),
                ("status_update", lambda: repository.update(record.trip_id, status=final_plan.status)),
            ):
                try:
                    await asyncio.to_thread(operation)
                except Exception as exc:  # noqa: BLE001 - plan remains usable from local state.
                    persistence_failures.append(_log_stage_failure(failed_stage, exc))
                    self._persistence_failed.add(record.trip_id)

            warning_events: list[AgentEvent] = []
            if persistence_failures:
                warning = (
                    "The plan finished, but part of the trip could not be saved. "
                    "It may be unavailable after the server restarts."
                )
                final_plan = self._with_warning(final_plan, warning)
                if self.settings.app_env == "development":
                    final_plan = final_plan.model_copy(
                        update={"development_details": persistence_failures}
                    )
                record.final_plan = final_plan
                warning_events.append(
                    AgentEvent(
                        trip_id=record.trip_id,
                        run_seq=0,
                        agent="system",
                        event_type="warning",
                        message=warning,
                    )
                )
                self._local_records[record.trip_id] = record
                try:
                    await asyncio.to_thread(repository.persist_plan, record.trip_id, final_plan)
                except Exception as exc:  # noqa: BLE001 - warning plan is still retained locally.
                    _log_stage_failure("persist_plan_with_warning", exc)

            for warning_event in warning_events:
                published_warning = await bus.publish(warning_event)
                persisted_events.append(
                    published_warning.model_dump(mode="json") | {"user_id": record.user_id}
                )

            done_event = terminal_event or AgentEvent(
                trip_id=record.trip_id,
                run_seq=bus.latest_seq + 1,
                agent="system",
                event_type="done",
                message="Orchestration finished.",
            )
            done_event = done_event.model_copy(
                update={"seq": bus.latest_seq + 1, "run_seq": bus.latest_seq + 1}
            )
            complete_event_batch = [
                *persisted_events,
                done_event.model_dump(mode="json") | {"user_id": record.user_id},
            ]
            try:
                await asyncio.to_thread(
                    repository.persist_events, record.trip_id, complete_event_batch
                )
            except Exception as exc:  # noqa: BLE001 - event storage is non-blocking to planning.
                failure = _log_stage_failure("persist_agent_logs", exc)
                self._persistence_failed.add(record.trip_id)
                warning = "The plan finished, but its live history could not be fully saved."
                final_plan = self._with_warning(final_plan, warning)
                if self.settings.app_env == "development":
                    final_plan = final_plan.model_copy(
                        update={"development_details": [*final_plan.development_details, failure]}
                    )
                record.final_plan = final_plan
                self._local_records[record.trip_id] = record
                try:
                    await asyncio.to_thread(repository.persist_plan, record.trip_id, final_plan)
                except Exception as persist_exc:  # noqa: BLE001 - local warning remains available.
                    _log_stage_failure("persist_plan_with_warning", persist_exc)
                published_warning = await bus.publish(
                    AgentEvent(
                        trip_id=record.trip_id,
                        run_seq=0,
                        agent="system",
                        event_type="warning",
                        message=warning,
                    )
                )
                done_event = done_event.model_copy(
                    update={"seq": bus.latest_seq + 1, "run_seq": bus.latest_seq + 1}
                )
                await bus.publish(done_event)
                # Best effort to preserve the terminal replay even if the larger batch failed.
                try:
                    await asyncio.to_thread(
                        repository.persist_events,
                        record.trip_id,
                        [
                            published_warning.model_dump(mode="json") | {"user_id": record.user_id},
                            done_event.model_dump(mode="json") | {"user_id": record.user_id},
                        ],
                    )
                except Exception as terminal_exc:  # noqa: BLE001 - already visible in live state.
                    _log_stage_failure("persist_agent_logs_terminal_retry", terminal_exc)
            else:
                if not bus.terminal:
                    await bus.publish(done_event)
        except Exception as exc:  # noqa: BLE001 - sanitize every graph/SDK failure at the API boundary.
            failure = _log_stage_failure(stage, exc)
            record.status = "failed"
            try:
                await asyncio.to_thread(repository.update, record.trip_id, status="failed")
            except Exception as persist_exc:  # noqa: BLE001 - failure status remains locally visible.
                _log_stage_failure("status_failed", persist_exc)
                self._persistence_failed.add(record.trip_id)
            if not bus.terminal:
                diagnostic_payload: dict[str, object] = {}
                if self.settings.app_env == "development":
                    diagnostic_payload = {
                        "stage": failure["stage"],
                        "exception_class": failure["exception_class"],
                        "error_code": failure["error_code"],
                        "status_code": failure["status_code"],
                        "postgres_code": failure["postgres_code"],
                    }
                published = await bus.publish(
                    AgentEvent(
                        trip_id=record.trip_id,
                        run_seq=0,
                        agent="system",
                        event_type="error",
                        message="A planning service failed; the plan could not be completed.",
                        payload=diagnostic_payload,
                    ),
                    terminal=True,
                )
                try:
                    await asyncio.to_thread(
                        repository.persist_events,
                        record.trip_id,
                        [published.model_dump(mode="json") | {"user_id": record.user_id}],
                    )
                except Exception as persist_exc:  # noqa: BLE001 - event remains in the live buffer.
                    _log_stage_failure("persist_agent_logs_error_event", persist_exc)
                    self._persistence_failed.add(record.trip_id)
        finally:
            await bus.finish()
            async with self._lock:
                self._active_runs = max(0, self._active_runs - 1)
                now = time.monotonic()
                self._finished_at[record.trip_id] = now
                self._repositories.pop(record.trip_id, None)
                if record.idempotency_key:
                    self._idempotency[(record.user_id, record.idempotency_key)] = (
                        record, now + self.settings.api_run_ttl_seconds
                    )

    @staticmethod
    def _with_warning(plan: FinalPlan, warning: str) -> FinalPlan:
        return plan.model_copy(
            update={"warnings": list(dict.fromkeys([*plan.warnings, warning]))}
        )

    async def evict_stale(self) -> None:
        async with self._lock:
            self._evict_locked(time.monotonic())

    async def get_record(self, repository: TripRepository, trip_id: str) -> TripRecord | None:
        """Read persisted state with a local fallback only after a reported write failure."""
        try:
            trip_id = UUID(trip_id).hex
        except ValueError:
            return None
        if trip_id in self._persistence_failed:
            return self._public_record(self._local_records.get(trip_id))
        persisted = await asyncio.to_thread(repository.get, trip_id)
        if persisted and persisted.status in {"queued", "running"} and trip_id not in self.events:
            plan = FinalPlan(
                trip_id=trip_id,
                status="failed",
                currency=persisted.request.currency,
                summary="Planning was interrupted by a backend restart. Delete this trip and start again.",
            )
            persisted = await asyncio.to_thread(
                repository.update, trip_id, status="failed", final_plan=plan
            )
        return self._public_record(persisted)

    def _public_record(self, record: TripRecord | None) -> TripRecord | None:
        if (
            record is not None
            and record.final_plan is not None
            and self.settings.app_env != "development"
            and record.final_plan.development_details
        ):
            return replace(
                record,
                final_plan=record.final_plan.model_copy(update={"development_details": []}),
            )
        return record

    def _remove_run_locked(self, trip_id: str) -> None:
        self.events.pop(trip_id, None)
        self._finished_at.pop(trip_id, None)
        self._repositories.pop(trip_id, None)
        self._local_records.pop(trip_id, None)
        self._persistence_failed.discard(trip_id)
        if isinstance(self.repository, InMemoryTripRepository):
            self.repository.delete(trip_id)

    def _evict_locked(self, now: float) -> None:
        for trip_id, finished_at in list(self._finished_at.items()):
            if now - finished_at >= self.settings.api_run_ttl_seconds:
                self._remove_run_locked(trip_id)
        for key, (_record, expires_at) in list(self._idempotency.items()):
            if expires_at is not None and now >= expires_at:
                self._idempotency.pop(key, None)

    @staticmethod
    def _sanitize_plan(plan: FinalPlan) -> FinalPlan:
        """Keep raw provider exception text out of public plan responses."""
        prefixes = ("flight_agent: ", "accommodation_agent: ", "activity_agent: ", "feasibility_probe: ")
        warnings = [
            "Planning service failed; the plan may be incomplete."
            if warning.startswith(prefixes)
            else "Remaining-slack enrichment could not be completed."
            if warning.startswith("Remaining-slack activity pass skipped:")
            else warning
            for warning in plan.warnings
        ]
        return plan.model_copy(update={"warnings": warnings})
