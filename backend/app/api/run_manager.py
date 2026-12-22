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

    def _make_llm(self, settings: Settings) -> LLMClient:
        return GeminiClient(settings) if settings.llm_mode == "gemini" else FakeLLM()

    async def create_run(
        self,
        *,
        request: TripRequest,
        user_id: str,
        idempotency_key: str | None,
        client_key: str,
    ) -> tuple[TripRecord, bool]:
        """Create and schedule a run; return ``(record, was_created)``."""
        async with self._lock:
            if idempotency_key:
                prior = self.repository.find_idempotent(user_id, idempotency_key)
                if prior is not None:
                    return prior, False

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
            self.repository.create(record)
            self.events[trip_id] = RunEventBus()
            self._active_runs += 1
            task = asyncio.create_task(self._execute(record), name=f"trip-run-{trip_id}")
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

    async def _execute(self, record: TripRecord) -> None:
        bus = self.events[record.trip_id]
        self.repository.update(record.trip_id, status="running")
        initial_state = {
            "trip_id": record.trip_id,
            "user_id": record.user_id,
            "request": record.request,
            "revision_history": [],
            "events": [],
            "errors": [],
        }
        try:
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
                        self.repository.update(
                            record.trip_id,
                            status=final_plan.status,
                            final_plan=final_plan,
                        )
                    for event in node_update.get("events", []):
                        parsed = event if isinstance(event, AgentEvent) else AgentEvent.model_validate(event)
                        await bus.publish(parsed)

            if final_plan is None:
                raise RuntimeError("Graph completed without a final plan.")
            if not bus.terminal:
                await bus.publish(
                    AgentEvent(
                        trip_id=record.trip_id,
                        run_seq=0,
                        agent="system",
                        event_type="done",
                        message="Orchestration finished.",
                    )
                )
        except Exception:  # noqa: BLE001 - sanitize every graph/SDK failure at the API boundary.
            self.repository.update(record.trip_id, status="failed")
            if not bus.terminal:
                await bus.publish(
                    AgentEvent(
                        trip_id=record.trip_id,
                        run_seq=0,
                        agent="system",
                        event_type="error",
                        message="A planning service failed; the plan could not be completed.",
                    ),
                    terminal=True,
                )
        finally:
            await bus.finish()
            async with self._lock:
                self._active_runs = max(0, self._active_runs - 1)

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
