"""Trip repository interface and in-memory Milestone 4 implementation."""

from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from threading import RLock
from typing import Any, Protocol

import httpx

from app.schemas.plan import FinalPlan
from app.schemas.trip_request import TripRequest
from app.supabase_http import supabase_tls


class SupabasePersistenceError(RuntimeError):
    """Safe structured description of an HTTP or PostgREST write failure."""

    def __init__(
        self,
        *,
        status_code: int | None = None,
        code: str | None = None,
        message: str | None = None,
        details: str | None = None,
        hint: str | None = None,
    ) -> None:
        super().__init__(message or "Supabase persistence request failed.")
        self.status_code = status_code
        self.code = code
        self.message = message or "Supabase persistence request failed."
        self.details = details
        self.hint = hint


def _optional_text(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


@dataclass
class TripRecord:
    """Run metadata stored behind the repository interface."""

    trip_id: str
    user_id: str
    request: TripRequest
    status: str = "queued"
    final_plan: FinalPlan | None = None
    idempotency_key: str | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))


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

    def persist_plan(self, trip_id: str, final_plan: FinalPlan) -> None: ...

    def persist_itinerary_items(self, trip_id: str, final_plan: FinalPlan) -> None: ...

    def for_access_token(self, token: str) -> "TripRepository": ...

    def list_for_user(self, user_id: str, *, offset: int, limit: int) -> list[dict[str, Any]]: ...

    def persist_events(self, trip_id: str, events: list[dict[str, Any]]) -> None: ...

    def get_events(self, trip_id: str, after_seq: int) -> list[dict[str, Any]]: ...


class InMemoryTripRepository:
    """Thread-safe process-local repository used until M6 persistence."""

    def __init__(self) -> None:
        self._records: dict[str, TripRecord] = {}
        self._lock = RLock()

    def create(self, record: TripRecord) -> None:
        with self._lock:
            self._records[record.trip_id] = record

    def for_access_token(self, token: str) -> "InMemoryTripRepository":
        del token
        return self

    def list_for_user(self, user_id: str, *, offset: int, limit: int) -> list[dict[str, Any]]:
        with self._lock:
            rows = [record for record in self._records.values() if record.user_id == user_id]
            rows.sort(key=lambda item: item.created_at, reverse=True)
            return [
                {
                    "id": record.trip_id,
                    "title": f"{record.request.origin} to {record.request.destination}",
                    "origin": record.request.origin,
                    "destination": record.request.destination,
                    "start_date": record.request.start_date,
                    "end_date": record.request.end_date,
                    "status": record.status,
                    "budget_minor": record.request.budget_minor,
                    "currency": record.request.currency,
                    "total_cost_minor": (
                        record.final_plan.budget_report.total_minor
                        if record.final_plan and record.final_plan.budget_report
                        else None
                    ),
                    "created_at": record.created_at,
                }
                for record in rows[offset : offset + limit]
            ]

    def persist_events(self, trip_id: str, events: list[dict[str, Any]]) -> None:
        del trip_id, events

    def get_events(self, trip_id: str, after_seq: int) -> list[dict[str, Any]]:
        del trip_id, after_seq
        return []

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

    def persist_plan(self, trip_id: str, final_plan: FinalPlan) -> None:
        self.update(trip_id, final_plan=final_plan)

    def persist_itinerary_items(self, trip_id: str, final_plan: FinalPlan) -> None:
        del trip_id, final_plan


class SupabaseTripRepository:
    """Supabase REST adapter using only anon key + the caller's access JWT."""

    def __init__(self, url: str, anon_key: str, access_token: str) -> None:
        self._url = url.rstrip("/")
        self._anon_key = anon_key
        self._access_token = access_token

    def for_access_token(self, token: str) -> "SupabaseTripRepository":
        return SupabaseTripRepository(self._url, self._anon_key, token)

    def _request(
        self,
        method: str,
        table: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any = None,
        prefer: str | None = None,
    ) -> Any:
        if not self._url or not self._anon_key:
            raise RuntimeError("Supabase persistence is not configured.")
        headers = {
            "apikey": self._anon_key,
            "Authorization": f"Bearer {self._access_token}",
            "Content-Type": "application/json",
        }
        if prefer:
            headers["Prefer"] = prefer
        try:
            response = httpx.request(
                method,
                f"{self._url}/rest/v1/{table}",
                params=params,
                json=json,
                headers=headers,
                verify=supabase_tls(),
                timeout=10.0,
            )
        except httpx.HTTPError as exc:
            raise SupabasePersistenceError(
                message="Supabase persistence HTTP request failed.",
            ) from exc
        if response.is_error:
            try:
                body = response.json()
            except ValueError:
                body = {}
            if not isinstance(body, dict):
                body = {}
            raise SupabasePersistenceError(
                status_code=response.status_code,
                code=_optional_text(body.get("code")),
                message=_optional_text(body.get("message")) or "Supabase rejected a persistence request.",
                details=_optional_text(body.get("details")),
                hint=_optional_text(body.get("hint")),
            )
        return response.json() if response.content else None

    @staticmethod
    def _uuid(value: str) -> str:
        return f"{value[:8]}-{value[8:12]}-{value[12:16]}-{value[16:20]}-{value[20:]}"

    @staticmethod
    def _trip_record(row: dict[str, Any]) -> TripRecord:
        trip_id = str(row["id"]).replace("-", "")
        request = TripRequest.model_validate(
            {
                "origin": row["origin"],
                "destination": row["destination"],
                "start_date": row["start_date"],
                "end_date": row["end_date"],
                "travelers": row["travelers"],
                "budget_minor": row["budget_minor"],
                "currency": row["currency"],
                "preferences": row["preferences"],
                "idempotency_key": row.get("idempotency_key"),
            },
            context={"today": date.fromisoformat(row["start_date"])},
        )
        plan_data = row.get("final_plan")
        return TripRecord(
            trip_id=trip_id,
            user_id=row["user_id"],
            request=request,
            status=row["status"],
            final_plan=FinalPlan.model_validate(plan_data) if plan_data else None,
            idempotency_key=row.get("idempotency_key"),
            created_at=datetime.fromisoformat(row["created_at"]),
        )

    def find_idempotent(self, user_id: str, key: str) -> TripRecord | None:
        rows = self._request(
            "GET", "trips", params={"select": "*", "user_id": f"eq.{user_id}", "idempotency_key": f"eq.{key}", "limit": "1"}
        )
        return self._trip_record(rows[0]) if rows else None

    def create(self, record: TripRecord) -> None:
        if record.idempotency_key:
            prior = self.find_idempotent(record.user_id, record.idempotency_key)
            if prior:
                record.trip_id = prior.trip_id
                return
        request = record.request
        row = {
            "id": self._uuid(record.trip_id),
            "user_id": record.user_id,
            "title": f"{request.origin} to {request.destination}",
            "origin": request.origin,
            "destination": request.destination,
            "start_date": request.start_date.isoformat(),
            "end_date": request.end_date.isoformat(),
            "travelers": request.travelers,
            "budget_minor": request.budget_minor,
            "currency": request.currency,
            "preferences": request.preferences.model_dump(mode="json"),
            "status": record.status,
            "idempotency_key": record.idempotency_key,
        }
        try:
            self._request("POST", "trips", json=row, prefer="return=minimal")
        except RuntimeError:
            if record.idempotency_key:
                prior = self.find_idempotent(record.user_id, record.idempotency_key)
                if prior:
                    record.trip_id = prior.trip_id
                    return
            raise

    def get(self, trip_id: str) -> TripRecord | None:
        rows = self._request("GET", "trips", params={"select": "*", "id": f"eq.{self._uuid(trip_id)}", "limit": "1"})
        return self._trip_record(rows[0]) if rows else None

    def delete(self, trip_id: str) -> None:
        self._request("DELETE", "trips", params={"id": f"eq.{self._uuid(trip_id)}"})

    def list_for_user(self, user_id: str, *, offset: int, limit: int) -> list[dict[str, Any]]:
        rows = self._request(
            "GET", "trips",
            params={
                "select": "id,title,origin,destination,start_date,end_date,status,budget_minor,currency,total_cost_minor,created_at",
                "user_id": f"eq.{user_id}",
                "order": "created_at.desc",
                "offset": str(offset),
                "limit": str(limit),
            },
        )
        return [{**row, "id": str(row["id"]).replace("-", "")} for row in rows]

    def update(
        self,
        trip_id: str,
        *,
        status: str | None = None,
        final_plan: FinalPlan | None = None,
    ) -> TripRecord | None:
        changes: dict[str, Any] = {}
        if status is not None:
            changes["status"] = status
        if final_plan is not None:
            changes["final_plan"] = final_plan.model_dump(mode="json")
            changes["revision_count"] = final_plan.revision_count
            changes["total_cost_minor"] = (
                final_plan.budget_report.total_minor if final_plan.budget_report else None
            )
        if changes:
            self._request("PATCH", "trips", params={"id": f"eq.{self._uuid(trip_id)}"}, json=changes)
        if final_plan is not None:
            self.persist_itinerary_items(trip_id, final_plan)
        return self.get(trip_id)

    def persist_plan(self, trip_id: str, final_plan: FinalPlan) -> None:
        self._request(
            "PATCH",
            "trips",
            params={"id": f"eq.{self._uuid(trip_id)}"},
            json={
                "final_plan": final_plan.model_dump(mode="json"),
                "revision_count": final_plan.revision_count,
                "total_cost_minor": (
                    final_plan.budget_report.total_minor if final_plan.budget_report else None
                ),
            },
            prefer="return=minimal",
        )

    def persist_itinerary_items(self, trip_id: str, final_plan: FinalPlan) -> None:
        existing = self.get(trip_id)
        if existing is None:
            raise SupabasePersistenceError(
                status_code=404,
                code="trip_not_found",
                message="The owned trip row was not found while saving itinerary items.",
            )
        uuid_id = self._uuid(trip_id)
        self._request("DELETE", "itinerary_items", params={"trip_id": f"eq.{uuid_id}"})
        items = self._itinerary_rows(uuid_id, existing.user_id, final_plan)
        if items:
            try:
                self._request("POST", "itinerary_items", json=items, prefer="return=minimal")
            except SupabasePersistenceError:
                failures = []
                for item in items:
                    try:
                        self._request("POST", "itinerary_items", json=item, prefer="return=minimal")
                    except SupabasePersistenceError as exc:
                        failures.append(exc)
                if failures:
                    raise failures[0]

    @staticmethod
    def _itinerary_rows(trip_id: str, user_id: str, plan: FinalPlan) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        if plan.selected_flight:
            flight = plan.selected_flight
            rows.append({
                "trip_id": trip_id, "user_id": user_id, "day_index": 0, "position": 0,
                "kind": "flight", "title": f"{flight.airline} {flight.flight_number}",
                "details": {**flight.model_dump(mode="json"), "departure_timezone": flight.departure_timezone,
                            "destination_timezone": flight.destination_timezone},
                "local_date": flight.depart_at.date().isoformat(),
                "start_time": flight.depart_at.time().isoformat(), "cost_minor": flight.price_minor,
                "provider": flight.source, "external_ref": flight.id,
            })
        if plan.selected_stay:
            stay = plan.selected_stay
            rows.append({
                "trip_id": trip_id, "user_id": user_id, "day_index": 0, "position": 1,
                "kind": "stay", "title": stay.name, "details": stay.model_dump(mode="json"),
                "cost_minor": stay.total_price_minor, "provider": stay.source, "external_ref": stay.id,
            })
        for day in plan.day_plans:
            for position, item in enumerate(day.items):
                rows.append({
                    "trip_id": trip_id, "user_id": user_id, "day_index": day.day_index,
                    "position": position, "kind": "activity", "title": item.name,
                    "details": {**item.model_dump(mode="json"), "timezone": day.timezone},
                    "local_date": day.date.isoformat(), "start_time": item.start_time,
                    "end_time": item.end_time, "cost_minor": item.cost_minor,
                    "provider": item.source, "external_ref": item.candidate_id,
                })
        columns = sorted(set().union(*(row.keys() for row in rows))) if rows else []
        return [{column: row.get(column) for column in columns} for row in rows]

    def persist_events(self, trip_id: str, events: list[dict[str, Any]]) -> None:
        if not events:
            return
        user_id = events[0]["user_id"]
        rows = [
            {
                "trip_id": self._uuid(trip_id), "user_id": user_id, "seq": event["seq"],
                "agent": event["agent"], "event_type": event["event_type"],
                "revision_no": event["revision_no"], "payload": event,
                "tokens_in": event.get("tokens_in"), "tokens_out": event.get("tokens_out"),
                "latency_ms": event.get("latency_ms"), "created_at": event["timestamp"],
            }
            for event in events
        ]
        params = {"on_conflict": "trip_id,seq"}
        prefer = "resolution=ignore-duplicates,return=minimal"
        try:
            self._request("POST", "agent_logs", params=params, json=rows, prefer=prefer)
        except SupabasePersistenceError:
            failures = []
            for row in rows:
                try:
                    self._request("POST", "agent_logs", params=params, json=row, prefer=prefer)
                except SupabasePersistenceError as exc:
                    failures.append(exc)
            if failures:
                raise failures[0]

    def get_events(self, trip_id: str, after_seq: int) -> list[dict[str, Any]]:
        rows = self._request(
            "GET", "agent_logs",
            params={
                "select": "payload", "trip_id": f"eq.{self._uuid(trip_id)}",
                "seq": f"gt.{after_seq}", "order": "seq.asc",
            },
        )
        return [row["payload"] for row in rows]
