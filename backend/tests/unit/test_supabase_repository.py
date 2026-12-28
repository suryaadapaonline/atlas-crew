"""Offline Supabase REST repository contracts."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any
from uuid import UUID

import httpx
from fastapi.testclient import TestClient

from app.api.dependencies import CurrentUser, get_current_user
from app.config import Settings
from app.main import create_app
from app.repositories.trips import SupabasePersistenceError, SupabaseTripRepository, TripRecord
from app.schemas.candidates import StayCandidate
from app.schemas.plan import ActivityItem, DayPlan, FinalPlan
from app.schemas.trip_request import TripRequest


def _record(trip_id: str = "d1f307efe7df46fcbad157fc00c7a0e8") -> TripRecord:
    start = date.today() + timedelta(days=20)
    return TripRecord(
        trip_id=trip_id,
        user_id="73c23cae-8dd4-4d7b-8112-41d898fb5212",
        request=TripRequest(
            origin="Bengaluru", destination="Goa", start_date=start,
            end_date=start + timedelta(days=3), budget_minor=900_000, currency="INR",
        ),
    )


class FakeRestLayer:
    def __init__(self) -> None:
        self.rows: dict[str, list[dict[str, Any]]] = {"trips": [], "itinerary_items": [], "agent_logs": []}
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self.token_owner = {"jwt-a": "73c23cae-8dd4-4d7b-8112-41d898fb5212", "jwt-b": "2d4a6ccf-9080-47c0-a263-5c1cf3bc5dd1"}

    def request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        table = url.rsplit("/", 1)[-1]
        params = kwargs.get("params") or {}
        body = kwargs.get("json")
        token = kwargs["headers"].get("Authorization", "").removeprefix("Bearer ")
        owner = self.token_owner.get(token)
        self.calls.append((method, table, kwargs))
        if table == "trips":
            rows = self.rows[table]
            if method == "POST":
                assert body["user_id"] == owner
                rows.append(dict(body) | {"created_at": "2026-01-01T00:00:00Z"})
                return httpx.Response(201)
            matches = [row for row in rows if row["user_id"] == owner]
            if "id" in params:
                matches = [row for row in matches if row["id"] == params["id"].removeprefix("eq.")]
            if method == "GET":
                return httpx.Response(200, json=matches[:1])
            if method == "PATCH" and matches:
                matches[0].update(body)
                return httpx.Response(204)
            if method == "DELETE" and matches:
                rows.remove(matches[0])
                return httpx.Response(204)
            return httpx.Response(204)
        return httpx.Response(200, json=[])


def test_saved_trip_list_ids_open_after_restart_and_orphans_are_interrupted(monkeypatch) -> None:
    fake = FakeRestLayer()
    monkeypatch.setattr(httpx, "request", fake.request)
    repository = SupabaseTripRepository("https://example.supabase.co", "anon-only", "jwt-a")
    record = _record()
    repository.create(record)
    plan = FinalPlan(
        trip_id=record.trip_id, status="completed", currency="INR", summary="Saved journey."
    )
    repository.update(record.trip_id, status="completed", final_plan=plan)
    app = create_app(Settings(_env_file=None, llm_mode="fake"), repository=repository)
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        user_id=record.user_id, access_token="jwt-a", expires_at=4_000_000_000
    )
    with TestClient(app) as client:
        listed_id = client.get("/api/trips").json()["items"][0]["trip_id"]
        assert listed_id == record.trip_id
        for identifier in (listed_id, str(UUID(listed_id))):
            response = client.get(f"/api/trips/{identifier}")
            assert response.status_code == 200
            assert response.json()["final_plan"]["summary"] == "Saved journey."
            assert client.get(f"/api/trips/{identifier}/stream").status_code == 200
        repository.update(record.trip_id, status="running", final_plan=None)
        response = client.get(f"/api/trips/{listed_id}")
        assert response.json()["status"] == "failed"
        assert "interrupted" in response.json()["final_plan"]["summary"]
        assert client.get(f"/api/trips/{listed_id}/stream").status_code == 200


def test_supabase_repository_uses_anon_key_and_user_jwt(monkeypatch) -> None:
    fake = FakeRestLayer()
    monkeypatch.setattr(httpx, "request", fake.request)
    repository = SupabaseTripRepository("https://example.supabase.co", "anon-only", "jwt-a")
    record = _record()

    repository.create(record)
    stored = repository.get(record.trip_id)
    assert stored is not None
    assert stored.user_id == record.user_id
    assert stored.trip_id == record.trip_id
    method, table, kwargs = fake.calls[0]
    assert (method, table) == ("POST", "trips")
    assert kwargs["headers"]["apikey"] == "anon-only"
    assert kwargs["headers"]["Authorization"] == "Bearer jwt-a"


def test_scoped_repository_keeps_anon_key_and_replaces_only_the_bearer_token(monkeypatch) -> None:
    captured: list[dict[str, Any]] = []

    def request(_method: str, _url: str, **kwargs: Any) -> httpx.Response:
        captured.append(kwargs)
        return httpx.Response(200, json=[])

    monkeypatch.setattr(httpx, "request", request)
    root = SupabaseTripRepository("https://example.supabase.co", "anon-key", "")
    scoped = root.for_access_token("caller-jwt")
    scoped.find_idempotent("73c23cae-8dd4-4d7b-8112-41d898fb5212", "key")

    assert captured[0]["headers"]["apikey"] == "anon-key"
    assert captured[0]["headers"]["Authorization"] == "Bearer caller-jwt"
    assert root._access_token == ""


def test_supabase_repository_respects_rls_for_other_user_ownership(monkeypatch) -> None:
    fake = FakeRestLayer()
    monkeypatch.setattr(httpx, "request", fake.request)
    owner_repo = SupabaseTripRepository("https://example.supabase.co", "anon-only", "jwt-a")
    other_repo = owner_repo.for_access_token("jwt-b")
    record = _record()
    owner_repo.create(record)

    assert owner_repo.get(record.trip_id) is not None
    assert other_repo.get(record.trip_id) is None


def test_persisted_event_replay_uses_seq_order_and_last_event_id(monkeypatch) -> None:
    captured: list[dict[str, Any]] = []

    def request(method: str, url: str, **kwargs: Any) -> httpx.Response:
        captured.append(kwargs)
        return httpx.Response(
            200,
            json=[{"payload": {"seq": 3, "event_type": "done"}}],
        )

    monkeypatch.setattr(httpx, "request", request)
    repository = SupabaseTripRepository("https://example.supabase.co", "anon-only", "jwt-a")
    events = repository.get_events("d1f307efe7df46fcbad157fc00c7a0e8", after_seq=2)
    assert events == [{"seq": 3, "event_type": "done"}]
    assert captured[0]["params"]["seq"] == "gt.2"
    assert captured[0]["params"]["order"] == "seq.asc"


def test_idempotency_lookup_is_user_scoped(monkeypatch) -> None:
    fake = FakeRestLayer()
    monkeypatch.setattr(httpx, "request", fake.request)
    owner_repo = SupabaseTripRepository("https://example.supabase.co", "anon-only", "jwt-a")
    other_repo = owner_repo.for_access_token("jwt-b")
    record = _record()
    record.idempotency_key = "idem-key"
    owner_repo.create(record)

    assert owner_repo.find_idempotent(record.user_id, "idem-key") is not None
    assert other_repo.find_idempotent(record.user_id, "idem-key") is None


def test_duplicate_idempotency_key_returns_the_original_trip(monkeypatch) -> None:
    fake = FakeRestLayer()
    monkeypatch.setattr(httpx, "request", fake.request)
    repository = SupabaseTripRepository("https://example.supabase.co", "anon-only", "jwt-a")
    original = _record()
    original.idempotency_key = "same-key"
    repository.create(original)

    duplicate = _record("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")
    duplicate.idempotency_key = "same-key"
    repository.create(duplicate)

    assert duplicate.trip_id == original.trip_id
    assert len(fake.rows["trips"]) == 1


def test_event_batch_replay_preserves_complete_payload_and_sequence(monkeypatch) -> None:
    stored: list[dict[str, Any]] = []
    captured: list[dict[str, Any]] = []

    def request(method: str, url: str, **kwargs: Any) -> httpx.Response:
        captured.append(kwargs)
        if method == "POST" and url.endswith("/agent_logs"):
            stored.extend(kwargs["json"])
            return httpx.Response(201)
        if method == "GET" and url.endswith("/agent_logs"):
            after_seq = int(kwargs["params"]["seq"].removeprefix("gt."))
            return httpx.Response(
                200,
                json=[{"payload": row["payload"]} for row in stored if row["seq"] > after_seq],
            )
        raise AssertionError(f"unexpected mocked request: {method} {url}")

    monkeypatch.setattr(httpx, "request", request)
    repository = SupabaseTripRepository("https://example.supabase.co", "anon-only", "jwt-a")
    live_events = [
        {
            "trip_id": "d1f307efe7df46fcbad157fc00c7a0e8", "seq": 1, "run_seq": 1,
            "agent": "system", "event_type": "run_started", "revision_no": 0,
            "message": "Starting.", "payload": {}, "timestamp": "2026-01-01T00:00:00Z",
            "user_id": "owner",
        },
        {
            "trip_id": "d1f307efe7df46fcbad157fc00c7a0e8", "seq": 2, "run_seq": 2,
            "agent": "system", "event_type": "done", "revision_no": 0,
            "message": "Finished.", "payload": {}, "timestamp": "2026-01-01T00:01:00Z",
            "user_id": "owner",
        },
    ]
    repository.persist_events("d1f307efe7df46fcbad157fc00c7a0e8", live_events)

    assert captured[0]["params"]["on_conflict"] == "trip_id,seq"
    assert captured[0]["headers"]["Prefer"] == "resolution=ignore-duplicates,return=minimal"
    assert repository.get_events("d1f307efe7df46fcbad157fc00c7a0e8", after_seq=0) == live_events
    assert repository.get_events("d1f307efe7df46fcbad157fc00c7a0e8", after_seq=1) == [live_events[1]]


def test_postgrest_error_preserves_safe_diagnostic_fields(monkeypatch) -> None:
    def request(_method: str, _url: str, **_kwargs: Any) -> httpx.Response:
        return httpx.Response(
            403,
            json={
                "code": "42501",
                "message": "new row violates row-level security policy",
                "details": "trips ownership check rejected the insert",
                "hint": "compare auth.uid() to user_id",
            },
        )

    monkeypatch.setattr(httpx, "request", request)
    repository = SupabaseTripRepository("https://example.supabase.co", "anon-key", "caller-jwt")

    try:
        repository._request("POST", "trips", json={})
    except SupabasePersistenceError as error:
        assert error.status_code == 403
        assert error.code == "42501"
        assert error.message == "new row violates row-level security policy"
        assert error.details == "trips ownership check rejected the insert"
        assert error.hint == "compare auth.uid() to user_id"
    else:
        raise AssertionError("Expected the structured PostgREST failure.")


def test_itinerary_batch_has_uniform_columns_and_retries_each_row(monkeypatch) -> None:
    repository = SupabaseTripRepository("https://example.supabase.co", "anon-only", "jwt-a")
    record = _record()
    monkeypatch.setattr(repository, "get", lambda _trip_id: record)
    plan = FinalPlan(
        trip_id=record.trip_id, status="completed", currency="INR", summary="A trip.",
        selected_stay=StayCandidate(
            id="stay-1", name="Test stay", neighborhood="Panjim", lat=15.49, lon=73.83,
            rating=4, nightly_rate_minor=100, total_price_minor=300, currency="INR", tier="budget",
        ),
        day_plans=[DayPlan(
            day_index=1, date=record.request.start_date, theme="A day",
            items=[ActivityItem(
                candidate_id="activity-1", name="A walk", category="nature", neighborhood="Panjim",
                lat=15.49, lon=73.83, slot="morning", start_time="09:00", end_time="10:00",
                duration_minutes=60, cost_minor=0,
            )],
        )],
    )
    calls: list[tuple[str, str, dict[str, Any]]] = []

    def request(method: str, table: str, **kwargs: Any) -> None:
        calls.append((method, table, kwargs))
        if method == "POST" and isinstance(kwargs["json"], list):
            raise SupabasePersistenceError(status_code=400, code="PGRST102", message="batch rejected")

    monkeypatch.setattr(repository, "_request", request)
    repository.persist_itinerary_items(record.trip_id, plan)
    batch = next(kwargs["json"] for method, table, kwargs in calls if method == "POST" and table == "itinerary_items" and isinstance(kwargs["json"], list))
    assert len(batch) == 2
    assert set(batch[0]) == set(batch[1])
    assert batch[0]["start_time"] is None
    assert batch[1]["start_time"] == "09:00"
    assert len([1 for method, table, kwargs in calls if method == "POST" and table == "itinerary_items" and isinstance(kwargs["json"], dict)]) == 2


def test_agent_log_batch_retries_rows_with_same_conflict_preference(monkeypatch) -> None:
    repository = SupabaseTripRepository("https://example.supabase.co", "anon-only", "jwt-a")
    calls: list[dict[str, Any]] = []

    def request(_method: str, _table: str, **kwargs: Any) -> None:
        calls.append(kwargs)
        if isinstance(kwargs["json"], list):
            raise SupabasePersistenceError(status_code=503, code="PGRST503", message="batch failed")

    monkeypatch.setattr(repository, "_request", request)
    events = [
        {"user_id": "owner", "seq": seq, "agent": "system", "event_type": "warning",
         "revision_no": 0, "timestamp": "2026-01-01T00:00:00Z"}
        for seq in (1, 2)
    ]
    repository.persist_events("d1f307efe7df46fcbad157fc00c7a0e8", events)
    assert len(calls) == 3
    assert all(call["params"] == {"on_conflict": "trip_id,seq"} for call in calls)
    assert all(call["prefer"] == "resolution=ignore-duplicates,return=minimal" for call in calls)
