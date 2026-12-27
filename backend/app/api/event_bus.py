"""Per-run event buffer with replay, heartbeats, and emit-time sequence numbers."""

import asyncio

from app.schemas.events import AgentEvent


class RunEventBus:
    """In-memory append-only event log for one trip run."""

    def __init__(self, *, allow_error_diagnostics: bool = False) -> None:
        self._events: list[AgentEvent] = []
        self._seq = 0
        self._terminal = False
        self._allow_error_diagnostics = allow_error_diagnostics
        self._condition = asyncio.Condition()

    async def publish(self, event: AgentEvent, *, terminal: bool = False) -> AgentEvent:
        """Assign the next sequence and publish an event atomically."""
        async with self._condition:
            self._seq += 1
            safe_event = event
            is_raw_slack_failure = (
                event.agent == "budget"
                and event.event_type == "warning"
                and event.message.startswith("Remaining-slack activity pass skipped:")
            )
            if event.event_type == "error" or is_raw_slack_failure:
                error_payload = {
                    key: value
                    for key, value in event.payload.items()
                    if key
                    in {
                        "stage",
                        "exception_class",
                        "error_code",
                        "status_code",
                        "postgres_code",
                    }
                    and isinstance(value, (str, int, type(None)))
                }
                safe_event = event.model_copy(
                    update={
                        "message": (
                            "Remaining-slack enrichment could not be completed."
                            if is_raw_slack_failure
                            else "A planning service failed; the plan may be incomplete."
                        ),
                        "payload": (
                            error_payload
                            if event.event_type == "error" and self._allow_error_diagnostics
                            else {}
                        ),
                    }
                )
            published = safe_event.model_copy(update={"seq": self._seq, "run_seq": self._seq})
            self._events.append(published)
            if published.event_type == "done" or terminal:
                self._terminal = True
            self._condition.notify_all()
            return published

    async def finish(self) -> None:
        """Wake stream consumers after the producer exits."""
        async with self._condition:
            self._terminal = True
            self._condition.notify_all()

    async def read_after(
        self,
        seq: int,
        timeout_seconds: float,
    ) -> tuple[list[AgentEvent], bool]:
        """Return buffered events newer than ``seq`` or an empty heartbeat timeout."""
        async with self._condition:
            if self._seq <= seq and not self._terminal:
                try:
                    await asyncio.wait_for(
                        self._condition.wait_for(
                            lambda: self._seq > seq or self._terminal
                        ),
                        timeout=timeout_seconds,
                    )
                except TimeoutError:
                    return [], False
            return [event for event in self._events if event.seq > seq], self._terminal

    @property
    def latest_seq(self) -> int:
        return self._seq

    @property
    def terminal(self) -> bool:
        return self._terminal
