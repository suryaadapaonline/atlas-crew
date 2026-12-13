"""Shared helper for emitting typed AgentEvent instances from graph nodes."""

from typing import Any

from app.graph.state import TripState
from app.schemas.events import AgentEvent, AgentName, EventType


def make_event(
    state: TripState,
    *,
    agent: AgentName,
    event_type: EventType,
    message: str,
    offset: int = 0,
    payload: dict[str, Any] | None = None,
) -> AgentEvent:
    """Create a typed AgentEvent anchored to current state event length and revision."""
    return AgentEvent(
        trip_id=state.get("trip_id", "unknown"),
        run_seq=len(state.get("events", [])) + offset,
        agent=agent,
        event_type=event_type,
        revision_no=state.get("revision_count", 0),
        message=message,
        payload=payload or {},
    )
