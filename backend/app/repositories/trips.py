"""Trip repository interface and in-memory Milestone 4 implementation."""

from dataclasses import dataclass
from threading import RLock
from typing import Protocol

from app.schemas.plan import FinalPlan
from app.schemas.trip_request import TripRequest


@dataclass
class TripRecord:
    """Run metadata stored behind the repository interface."""

    trip_id: str
    user_id: str
    request: TripRequest
    status: str = "queued"
    final_plan: FinalPlan | None = None
    idempotency_key: str | None = None


class TripRepository(Protocol):
    """Persistence boundary to be backed by Supabase in Milestone 6."""

    def create(self, record: TripRecord) -> None: ...

    def get(self, trip_id: str) -> TripRecord | None: ...

    def delete(self, trip_id: str) -> None: ...

    def find_idempotent(self, user_id: str, key: str) -> TripRecord | None: ...

    def update(
        self,
        trip_id: str,
        *,
        status: str | None = None,
        final_plan: FinalPlan | None = None,
    ) -> TripRecord | None: ...


class InMemoryTripRepository:
    """Thread-safe process-local repository used until M6 persistence."""

    def __init__(self) -> None:
        self._records: dict[str, TripRecord] = {}
        self._lock = RLock()

    def create(self, record: TripRecord) -> None:
        with self._lock:
            self._records[record.trip_id] = record

    def get(self, trip_id: str) -> TripRecord | None:
        with self._lock:
            return self._records.get(trip_id)

    def delete(self, trip_id: str) -> None:
        with self._lock:
            self._records.pop(trip_id, None)

    def find_idempotent(self, user_id: str, key: str) -> TripRecord | None:
        with self._lock:
            return next(
                (
                    record
                    for record in self._records.values()
                    if record.user_id == user_id and record.idempotency_key == key
                ),
                None,
            )

    def update(
        self,
        trip_id: str,
        *,
        status: str | None = None,
        final_plan: FinalPlan | None = None,
    ) -> TripRecord | None:
        with self._lock:
            record = self._records.get(trip_id)
            if record is None:
                return None
            if status is not None:
                record.status = status
            if final_plan is not None:
                record.final_plan = final_plan
            return record
