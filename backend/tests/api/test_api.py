"""Offline API, background-run, and SSE integration tests."""

import json
import time
from datetime import date, timedelta

from fastapi.testclient import TestClient

from app.api.dependencies import CurrentUser, get_current_user
from app.api.routes import default_rate_limit_key
from app.config import Settings
from app.llm.fake import FakeLLM
from app.main import create_app
from app.providers.base import ProviderError
from app.providers.mock.adapters import MockFlightProvider
from app.providers.registry import ProviderBundle, get_providers
from app.schemas.trip_request import TripPreferences


def _settings(**overrides) -> Settings:
    return Settings(_env_file=None, llm_mode="fake", **overrides)


def _request_payload() -> dict:
    start = date.today() + timedelta(days=20)
    return {
        "origin": "Bengaluru",
        "destination": "Goa",
        "start_date": start.isoformat(),
        "end_date": (start + timedelta(days=4)).isoformat(),
        "travelers": 1,
        "budget_minor": 9_000_000,
        "currency": "INR",
        "preferences": TripPreferences(pace="balanced").model_dump(),
    }


def _test_app(*args, **kwargs):
    app = create_app(*args, **kwargs)
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        user_id="test-user", access_token="test-access-token", expires_at=4_000_000_000
    )
    return app


def _wait_until_done(client: TestClient, trip_id: str) -> dict:
    for _ in range(300):
        response = client.get(f"/api/trips/{trip_id}")
        assert response.status_code == 200
        body = response.json()
        if body["status"] not in {"queued", "running"}:
            return body
        time.sleep(0.01)
    raise AssertionError("trip run did not finish")


def _event_ids(sse_body: str) -> list[int]:
    return [int(line[4:]) for line in sse_body.splitlines() if line.startswith("id: ")]


def test_full_stream_replays_events_with_monotonic_ids_through_done() -> None:
    with TestClient(_test_app(_settings())) as client:
        created = client.post("/api/trips", json=_request_payload())
        assert created.status_code == 202
        trip_id = created.json()["trip_id"]
        response = client.get(f"/api/trips/{trip_id}/stream")

        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        ids = _event_ids(response.text)
        assert ids == list(range(1, len(ids) + 1))
        event_types = [
            line.removeprefix("event: ")
            for line in response.text.splitlines()
            if line.startswith("event: ")
        ]
        assert "agent_completed" in event_types
        event_data = [
            json.loads(line.removeprefix("data: "))
            for line in response.text.splitlines()
            if line.startswith("data: ")
        ]
        assert {event["agent"] for event in event_data}.issuperset(
            {"flight", "stay", "activity"}
        )
        assert "event: done\n" in response.text
        final = _wait_until_done(client, trip_id)
        assert final["final_plan"] is not None
        emitted_warnings = [
            event["message"] for event in event_data if event["event_type"] == "warning"
        ]
        assert set(emitted_warnings) <= set(final["final_plan"]["warnings"])


def test_late_connect_and_last_event_id_replay_buffered_events() -> None:
    with TestClient(_test_app(_settings())) as client:
        trip_id = client.post("/api/trips", json=_request_payload()).json()["trip_id"]
        _wait_until_done(client, trip_id)

        full = client.get(f"/api/trips/{trip_id}/stream")
        all_ids = _event_ids(full.text)
        resumed = client.get(
            f"/api/trips/{trip_id}/stream",
            headers={"Last-Event-ID": "2"},
        )

        assert all_ids[:2] == [1, 2]
        assert _event_ids(resumed.text) == all_ids[2:]


def test_idempotency_key_returns_same_trip_without_starting_another_run() -> None:
    llm_instances: list[FakeLLM] = []

    def make_llm(_settings: Settings) -> FakeLLM:
        llm = FakeLLM()
        llm_instances.append(llm)
        return llm

    with TestClient(_test_app(_settings(), llm_factory=make_llm)) as client:
        headers = {"Idempotency-Key": "same-request-123"}
        first = client.post("/api/trips", json=_request_payload(), headers=headers)
        second = client.post("/api/trips", json=_request_payload(), headers=headers)

        assert first.status_code == second.status_code == 202
        assert first.json()["trip_id"] == second.json()["trip_id"]
        _wait_until_done(client, first.json()["trip_id"])
        assert len(llm_instances) == 1


def test_invalid_trip_request_returns_consistent_422() -> None:
    response = TestClient(_test_app(_settings())).post(
        "/api/trips", json={**_request_payload(), "budget_minor": 0}
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
    assert response.json()["error"]["details"]


def test_protected_api_requires_a_valid_bearer_token() -> None:
    response = TestClient(create_app(_settings())).get("/api/trips")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"


def test_list_and_delete_trips_are_user_scoped() -> None:
    app = _test_app(_settings())
    with TestClient(app) as client:
        trip_id = client.post("/api/trips", json=_request_payload()).json()["trip_id"]
        _wait_until_done(client, trip_id)
        listed = client.get("/api/trips?offset=0&limit=10")
        assert listed.status_code == 200
        assert [item["trip_id"] for item in listed.json()["items"]] == [trip_id]
        app.dependency_overrides[get_current_user] = lambda: CurrentUser(
            user_id="other-user", access_token="other-token", expires_at=4_000_000_000
        )
        assert client.delete(f"/api/trips/{trip_id}").status_code == 404
        app.dependency_overrides[get_current_user] = lambda: CurrentUser(
            user_id="test-user", access_token="test-access-token", expires_at=4_000_000_000
        )
        deleted = client.delete(f"/api/trips/{trip_id}")
        assert deleted.status_code == 204
        assert client.get(f"/api/trips/{trip_id}").status_code == 404


def test_trip_owned_by_another_user_is_hidden_with_404() -> None:
    app = _test_app(_settings())
    with TestClient(app) as client:
        trip_id = client.post("/api/trips", json=_request_payload()).json()["trip_id"]
        _wait_until_done(client, trip_id)
        app.dependency_overrides[get_current_user] = lambda: CurrentUser(
            user_id="other-user", access_token="other-token", expires_at=4_000_000_000
        )

        trip_response = client.get(f"/api/trips/{trip_id}")
        stream_response = client.get(f"/api/trips/{trip_id}/stream")

        assert trip_response.status_code == stream_response.status_code == 404
        assert trip_response.json()["error"]["code"] == "trip_not_found"


def test_raw_provider_errors_are_not_exposed_by_api() -> None:
    class FailingFlightProvider(MockFlightProvider):
        def search_flights(self, request, **kwargs):
            raise ProviderError("flights", "upstream_error", "private upstream detail")

    def providers_factory(settings: Settings) -> ProviderBundle:
        defaults = get_providers(settings)
        return ProviderBundle(
            flights=FailingFlightProvider(), stays=defaults.stays, places=defaults.places
        )

    with TestClient(
        _test_app(_settings(), providers_factory=providers_factory)
    ) as client:
        trip_id = client.post("/api/trips", json=_request_payload()).json()["trip_id"]
        response = client.get(f"/api/trips/{trip_id}/stream")
        status = client.get(f"/api/trips/{trip_id}")

        assert response.status_code == status.status_code == 200
        assert "private upstream detail" not in response.text
        assert "private upstream detail" not in json.dumps(status.json())
        assert "event: done\n" in response.text


def test_rate_limit_returns_429_and_retry_after() -> None:
    with TestClient(_test_app(_settings(api_rate_limit_per_minute=1))) as client:
        first = client.post("/api/trips", json=_request_payload())
        second = client.post("/api/trips", json=_request_payload())

        assert first.status_code == 202
        assert second.status_code == 429
        assert int(second.headers["Retry-After"]) >= 1
        assert second.json()["error"]["code"] == "rate_limited"


def test_concurrent_run_cap_returns_429_and_retry_after() -> None:
    class SlowFakeLLM(FakeLLM):
        def propose_allocation_weights(self, request, feasibility):
            time.sleep(0.2)
            return super().propose_allocation_weights(request, feasibility)

    app = _test_app(
            _settings(api_max_concurrent_runs=1),
            llm_factory=lambda _settings: SlowFakeLLM(),
        )
    with TestClient(app) as client:
        first = client.post("/api/trips", json=_request_payload())
        assert app.state.run_manager._tasks
        second = client.post("/api/trips", json=_request_payload())

        assert first.status_code == 202
        assert second.status_code == 429
        assert second.json()["error"]["code"] == "too_many_active_runs"
        assert int(second.headers["Retry-After"]) >= 1


def test_disconnect_does_not_cancel_background_run() -> None:
    class SlowFakeLLM(FakeLLM):
        def propose_allocation_weights(self, request, feasibility):
            time.sleep(0.15)
            return super().propose_allocation_weights(request, feasibility)

    with TestClient(
        _test_app(_settings(), llm_factory=lambda _settings: SlowFakeLLM())
    ) as client:
        trip_id = client.post("/api/trips", json=_request_payload()).json()["trip_id"]
        with client.stream("GET", f"/api/trips/{trip_id}/stream") as response:
            assert response.status_code == 200
            next(line for line in response.iter_lines() if line.startswith("id: "))

        final_record = _wait_until_done(client, trip_id)
        assert final_record["status"] == "completed"
        assert final_record["final_plan"] is not None


def test_sse_heartbeat_is_emitted_while_worker_is_waiting() -> None:
    class SlowFlightProvider(MockFlightProvider):
        def search_flights(self, request, **kwargs):
            time.sleep(0.15)
            return super().search_flights(request, **kwargs)

    def providers_factory(settings: Settings) -> ProviderBundle:
        defaults = get_providers(settings)
        return ProviderBundle(
            flights=SlowFlightProvider(), stays=defaults.stays, places=defaults.places
        )

    with TestClient(
        _test_app(
            _settings(api_sse_heartbeat_seconds=0.02), providers_factory=providers_factory
        )
    ) as client:
        trip_id = client.post("/api/trips", json=_request_payload()).json()["trip_id"]
        response = client.get(f"/api/trips/{trip_id}/stream")

        assert ": heartbeat\n\n" in response.text


def test_health_openapi_and_stream_contract_are_documented() -> None:
    with TestClient(_test_app(_settings())) as client:
        health = client.get("/health")
        openapi = client.get("/openapi.json").json()

        assert health.status_code == 200
        assert health.json()["status"] == "ok"
        assert "/api/trips/{trip_id}/stream" in openapi["paths"]
        assert "text/event-stream" in json.dumps(
            openapi["paths"]["/api/trips/{trip_id}/stream"]
        )
        stream_schema = openapi["paths"]["/api/trips/{trip_id}/stream"]["get"]["responses"]["200"]["content"]["text/event-stream"]
        assert stream_schema["x-sse-event-schema"]["$ref"] == "#/components/schemas/AgentEvent"
        assert openapi["components"]["schemas"]["AgentEvent"]["properties"]["seq"]["type"] == "integer"


def test_finished_run_expires_with_its_event_buffer() -> None:
    with TestClient(_test_app(_settings(api_run_ttl_seconds=1))) as client:
        trip_id = client.post("/api/trips", json=_request_payload()).json()["trip_id"]
        _wait_until_done(client, trip_id)
        manager = client.app.state.run_manager
        assert trip_id in manager.events
        manager._finished_at[trip_id] = time.monotonic() - 2
        response = client.get(f"/api/trips/{trip_id}")
        assert response.status_code == 404
        assert trip_id not in manager.events


def test_stored_run_cap_evicts_oldest_finished_run() -> None:
    with TestClient(_test_app(_settings(api_max_stored_runs=1))) as client:
        first = client.post("/api/trips", json=_request_payload()).json()["trip_id"]
        _wait_until_done(client, first)
        second = client.post("/api/trips", json=_request_payload()).json()["trip_id"]
        assert client.get(f"/api/trips/{first}").status_code == 404
        assert client.get(f"/api/trips/{second}").status_code == 200


def test_proxy_forwarding_is_ignored_unless_configured_and_resolver_is_pluggable() -> None:
    from starlette.requests import Request

    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": "GET", "scheme": "http", "path": "/", "raw_path": b"/",
        "query_string": b"", "headers": [(b"x-forwarded-for", b"198.51.100.9, 10.0.0.4")],
        "client": ("10.0.0.3", 1234), "server": ("test", 80),
    }
    request = Request(scope)
    assert default_rate_limit_key(request, 0) == "10.0.0.3"
    assert default_rate_limit_key(request, 1) == "198.51.100.9"
    assert default_rate_limit_key(request, 2) == "198.51.100.9"


def test_unexpected_run_exception_is_sanitized_terminal_error_and_failed_status() -> None:
    def broken_factory(_settings: Settings):
        raise RuntimeError("private secret detail")

    with TestClient(_test_app(_settings(), llm_factory=broken_factory)) as client:
        trip_id = client.post("/api/trips", json=_request_payload()).json()["trip_id"]
        stream = client.get(f"/api/trips/{trip_id}/stream")
        result = client.get(f"/api/trips/{trip_id}").json()
        assert "event: error\n" in stream.text
        assert "private secret detail" not in stream.text
        assert result["status"] == "failed"
        assert not client.app.state.run_manager._tasks


def test_persistence_failure_keeps_graph_completed_and_warns_user() -> None:
    from app.repositories.trips import InMemoryTripRepository

    class FailingEventRepository(InMemoryTripRepository):
        def persist_events(self, trip_id: str, events: list[dict]) -> None:
            del trip_id, events
            raise RuntimeError("private database details")

    app = _test_app(_settings(), repository=FailingEventRepository())
    with TestClient(app) as client:
        trip_id = client.post("/api/trips", json=_request_payload()).json()["trip_id"]
        stream = client.get(f"/api/trips/{trip_id}/stream")
        result = client.get(f"/api/trips/{trip_id}").json()
        assert result["status"] == "completed"
        assert result["final_plan"] is not None
        assert any("could not be fully saved" in item for item in result["final_plan"]["warnings"])
        assert "could not be fully saved" in stream.text
        assert "private database details" not in stream.text
