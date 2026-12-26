"""Background graph execution and in-memory per-run event/replay management."""

import asyncio
import math
import time
from collections import defaultdict, deque
from collections.abc import Callable
from uuid import uuid4

from langgraph.graph.state import CompiledStateGraph

from app.api.event_bus import RunEventBus
from app.config import Settings
from app.graph.builder import build_trip_graph
from app.llm.client import LLMClient
from app.llm.fake import FakeLLM
from app.llm.gemini import GeminiClient
from app.providers.registry import ProviderBundle, get_providers
from app.repositories.trips import InMemoryTripRepository, TripRecord, TripRepository
from app.schemas.events import AgentEvent
from app.schemas.plan import FinalPlan
from app.schemas.trip_request import TripRequest

LLMFactory = Callable[[Settings], LLMClient]
ProviderFactory = Callable[[Settings], ProviderBundle]
GraphFactory = Callable[..., CompiledStateGraph]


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
        self.llm_factory = llm_factory or self._make_llm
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

    def _make_llm(self, settings: Settings) -> LLMClient:
        return GeminiClient(settings) if settings.llm_mode == "gemini" else FakeLLM()

    async def create_run(
        self,
        *,
        request: TripRequest,
        user_id: str,
        access_token: str,
        idempotency_key: str | None,
        client_key: str,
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
                persisted = await asyncio.to_thread(repository.find_idempotent, user_id, idempotency_key)
                if persisted is not None:
                    self._idempotency[idem] = (persisted, None)
                    return persisted, False

            retry_after = self._check_rate_limit(client_key)
            if retry_after:
                raise RunLimitError(retry_after)
            if self._active_runs >= self.settings.api_max_concurrent_runs:
                raise RunLimitError(1, code="too_many_active_runs")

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
            except RuntimeError as exc:
                raise RunLimitError(1, code="persistence_unavailable") from exc
            if record.trip_id != requested_trip_id:
                original = await asyncio.to_thread(repository.get, record.trip_id)
                if original is None:
                    raise RunLimitError(1, code="persistence_unavailable")
                return original, False
            self._repositories[trip_id] = repository
            self._local_records[trip_id] = record
            if idempotency_key:
                self._idempotency[(user_id, idempotency_key)] = (record, None)
            self.events[trip_id] = RunEventBus()
            self._active_runs += 1
            task = asyncio.create_task(
                self._execute(record, repository), name=f"trip-run-{trip_id}"
            )
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
            return record, True

    def _check_rate_limit(self, client_key: str) -> int:
        now = time.monotonic()
        window = self.settings.api_rate_limit_window_seconds
        timestamps = self._client_requests[client_key]
        while timestamps and now - timestamps[0] >= window:
            timestamps.popleft()
        if len(timestamps) >= self.settings.api_rate_limit_per_minute:
            return math.ceil(window - (now - timestamps[0]))
        timestamps.append(now)
        return 0

    async def _execute(self, record: TripRecord, repository: TripRepository) -> None:
        bus = self.events[record.trip_id]
        initial_state = {
            "trip_id": record.trip_id,
            "user_id": record.user_id,
            "request": record.request,
            "revision_history": [],
            "events": [],
            "errors": [],
        }
        try:
            persisted_events: list[dict] = []
            record.status = "running"
            try:
                await asyncio.to_thread(repository.update, record.trip_id, status="running")
            except Exception:  # noqa: BLE001 - the graph must still run after a storage failure.
                self._persistence_failed.add(record.trip_id)
            llm = await asyncio.to_thread(self.llm_factory, self.settings)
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
                    repository.update,
                    record.trip_id,
                    status=final_plan.status,
                    final_plan=final_plan,
                )
                await asyncio.to_thread(
                    repository.persist_events, record.trip_id, complete_event_batch
                )
            except Exception:  # noqa: BLE001 - persistence failure is reported to the live caller.
                self._persistence_failed.add(record.trip_id)
                warning = "This trip could not be fully saved; it may be unavailable after the server restarts."
                await bus.publish(
                    AgentEvent(
                        trip_id=record.trip_id,
                        run_seq=0,
                        agent="system",
                        event_type="warning",
                        message=warning,
                    )
                )
                final_plan = final_plan.model_copy(
                    update={"warnings": list(dict.fromkeys([*final_plan.warnings, warning]))}
                )
                record.status = final_plan.status
                record.final_plan = final_plan
                try:
                    await asyncio.to_thread(
                        repository.update,
                        record.trip_id,
                        status=final_plan.status,
                        final_plan=final_plan,
                    )
                except Exception:  # noqa: BLE001 - best effort after primary failure.
                    self.repository.update(
                        record.trip_id, status=final_plan.status, final_plan=final_plan
                    )
            else:
                record.status = final_plan.status
                record.final_plan = final_plan
            if not bus.terminal:
                done_event = done_event.model_copy(
                    update={"seq": bus.latest_seq + 1, "run_seq": bus.latest_seq + 1}
                )
                await bus.publish(done_event)
        except Exception:  # noqa: BLE001 - sanitize every graph/SDK failure at the API boundary.
            record.status = "failed"
            try:
                await asyncio.to_thread(repository.update, record.trip_id, status="failed")
            except Exception:  # noqa: BLE001 - the run failure remains visible on its event stream.
                self._persistence_failed.add(record.trip_id)
            if not bus.terminal:
                published = await bus.publish(
                    AgentEvent(
                        trip_id=record.trip_id,
                        run_seq=0,
                        agent="system",
                        event_type="error",
                        message="A planning service failed; the plan could not be completed.",
                    ),
                    terminal=True,
                )
                try:
                    await asyncio.to_thread(
                        repository.persist_events,
                        record.trip_id,
                        [published.model_dump(mode="json") | {"user_id": record.user_id}],
                    )
                except Exception:  # noqa: BLE001 - the terminal event remains in the live buffer.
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

    async def evict_stale(self) -> None:
        async with self._lock:
            self._evict_locked(time.monotonic())

    async def get_record(self, repository: TripRepository, trip_id: str) -> TripRecord | None:
        """Read persisted state with a local fallback only after a reported write failure."""
        try:
            persisted = await asyncio.to_thread(repository.get, trip_id)
        except Exception:  # noqa: BLE001 - persistence failures may leave a useful local result.
            persisted = None
        if trip_id in self._persistence_failed:
            return self._local_records.get(trip_id)
        return persisted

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
