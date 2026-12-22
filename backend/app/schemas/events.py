"""Typed SSE, metrics, and logging event schemas."""

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

AgentName = Literal["manager", "flight", "stay", "activity", "budget", "system"]
EventType = Literal[
    "run_started",
    "feasibility_result",
    "agent_started",
    "agent_progress",
    "agent_completed",
    "budget_checked",
    "revision_issued",
    "worker_retry_issued",
    "plan_ready",
    "warning",
    "error",
    "done",
]


class LLMMetrics(BaseModel):
    """Per-call LLM observability metrics (feeds SSE events and M6 agent_logs)."""

    tokens_in: int = Field(default=0, ge=0)
    tokens_out: int = Field(default=0, ge=0)
    latency_ms: int = Field(default=0, ge=0)
    model: str
    prompt_version: str


class AgentEvent(BaseModel):
    """Observable event emitted by every node in the orchestration graph."""

    trip_id: str
    seq: int = Field(default=0, ge=0, description="Monotonic event sequence assigned by the run event bus.")
    run_seq: int = Field(ge=0)
    agent: AgentName
    event_type: EventType
    revision_no: int = Field(default=0, ge=0)
    message: str
    payload: dict[str, Any] = Field(default_factory=dict)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


class NodeError(BaseModel):
    """Structured error captured without losing partial state."""

    node: str
    code: str
    message: str
    recoverable: bool = True
    retryable: bool = False
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
