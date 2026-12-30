"""Offline API, background-run, and SSE integration tests."""

import json
import logging
import time
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import CurrentUser, get_current_user
from app.api.routes import default_rate_limit_key
from app.api.run_manager import _log_stage_failure
from app.config import Settings
from app.llm.fake import FakeLLM
from app.main import create_app
from app.providers.base import ProviderError
from app.providers.mock.adapters import MockFlightProvider
from app.providers.registry import ProviderBundle, get_providers
from app.repositories.trips import InMemoryTripRepository, SupabasePersistenceError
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


def test_destination_with_stray_punctuation_returns_422() -> None:
    response = TestClient(_test_app(_settings())).post(
        "/api/trips", json={**_request_payload(), "destination": "Goa`"}
    )
    assert response.status_code == 422
    assert "Use only letters" in str(response.json())

    non_text = TestClient(_test_app(_settings())).post(
        "/api/trips", json={**_request_payload(), "destination": 123}
    )
    assert non_text.status_code == 422


def test_protected_api_requires_a_valid_bearer_token() -> None:
    response = TestClient(create_app(_settings())).get("/api/trips")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"


def test_cors_allows_authorization_and_frontend_origin() -> None:
    app = create_app(_settings(api_cors_origins=["http://localhost:3000"]))
    response = TestClient(app).options(
        "/api/trips",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type,idempotency-key",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert "authorization" in response.headers["access-control-allow-headers"].lower()


def test_list_and_delete_trips_are_user_scoped() -> None:
    app = _test_app(_settings())
    with TestClient(app) as client:
        trip_id = client.post("/api/trips", json=_request_payload()).json()["trip_id"]
        _wait_until_done(client, trip_id)
        listed = client.get("/api/trips?offset=0&limit=10")
        assert listed.status_code == 200
        assert [item["trip_id"] for item in listed.json()["items"]] == [trip_id]
        assert listed.json()["items"][0]["currency"] == "INR"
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


@pytest.mark.parametrize("limit", ["user", "ip"])
def test_trip_creation_limits_user_and_ip_independently(limit) -> None:
    cfg = _settings(
        api_rate_limit_per_minute=1 if limit == "user" else 10,
        api_ip_limit_per_minute=1 if limit == "ip" else 10,
    )
    app = _test_app(cfg, rate_limit_key_resolver=lambda request, _: request.headers["test-ip"])
    owner = "test-user"
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        user_id=owner, access_token="mock-token", expires_at=4_000_000_000,
    )
    with TestClient(app) as client:
        def create(ip):
            return client.post("/api/trips", json=_request_payload(), headers={"test-ip": ip})

        assert create("198.51.100.1").status_code == 202
        if limit == "ip":
            owner = "another-user"
        rejected = create("198.51.100.1" if limit == "ip" else "198.51.100.2")
        assert rejected.status_code == 429
        assert int(rejected.headers["Retry-After"]) > 0
        owner = "third-user"
        assert create("198.51.100.3").status_code == 202


def test_guest_trip_cap_allows_idempotent_replays_and_deleting_to_free_a_slot() -> None:
    app = _test_app(_settings())
    guest = True
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        user_id="guest-user", access_token="mock-token", expires_at=4_000_000_000,
        is_anonymous=guest,
    )
    with TestClient(app) as client:
        def create(key):
            return client.post("/api/trips", json=_request_payload(), headers={"Idempotency-Key": key})

        ids = []
        for index in range(5):
            response = create(f"guest-trip-{index}")
            assert response.status_code == 202
            ids.append(response.json()["trip_id"])
            _wait_until_done(client, ids[-1])
        assert create("guest-trip-0").json()["trip_id"] == ids[0]
        rejected = create("guest-trip-5")
        assert rejected.status_code == 429
        assert rejected.json()["error"]["code"] == "guest_trip_limit"
        assert client.delete(f"/api/trips/{ids[0]}").status_code == 204
        response = create("guest-trip-5")
        assert response.status_code == 202
        _wait_until_done(client, response.json()["trip_id"])
        guest = False
        assert create("registered-trip").status_code == 202


@pytest.mark.parametrize("gemini_disabled", [False, True])
def test_fake_is_default_even_when_gemini_is_configured_and_opt_in_respects_kill_switch(
    tmp_path, gemini_disabled,
) -> None:
    settings = Settings(
        _env_file=None, app_env="production", llm_mode="gemini", gemini_api_key="mock-key",
        gemini_usage_db=tmp_path / "usage.sqlite3", gemini_disabled=gemini_disabled,
    )
    modes = []

    def factory(config):
        modes.append(config.llm_mode)
        return FakeLLM()

    with TestClient(_test_app(settings, llm_factory=factory)) as client:
        result = client.post("/api/trips", json=_request_payload())
        assert result.status_code == 202
        _wait_until_done(client, result.json()["trip_id"])
        assert modes == ["fake"]
        assert not settings.gemini_usage_db.exists()
        result = client.post("/api/trips", json=_request_payload(), headers={"X-LLM-Mode": "gemini"})
        assert result.status_code == (403 if gemini_disabled else 202)
        if not gemini_disabled:
            _wait_until_done(client, result.json()["trip_id"])
            assert modes == ["fake", "gemini"]


def test_exhausted_gemini_daily_limit_rejects_only_opted_in_runs(tmp_path) -> None:
    cfg = Settings(
        _env_file=None, llm_mode="gemini", gemini_api_key="mock-key",
        gemini_daily_calls=0, gemini_usage_db=tmp_path / "usage.sqlite3",
    )
    with TestClient(_test_app(cfg)) as client:
        rejected = client.post("/api/trips", json=_request_payload(), headers={"X-LLM-Mode": "gemini"})
        assert rejected.status_code == 429
        assert rejected.json()["error"]["code"] == "gemini_limit"
        assert 1 <= int(rejected.headers["Retry-After"]) <= 86400
        assert client.post("/api/trips", json=_request_payload()).status_code == 202


def test_production_api_blocks_oversize_bodies_and_enforces_cors_and_security_headers() -> None:
    origin = "https://atlas.example"
    cfg = _settings(app_env="production", api_cors_origins=[origin], api_max_request_bytes=1024)
    with TestClient(_test_app(cfg)) as client:
        def preflight(request_origin):
            return client.options("/api/trips", headers={
                "Origin": request_origin, "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Authorization,X-LLM-Mode",
            })

        allowed = preflight(origin)
        denied = preflight("https://other.example")
        assert allowed.status_code == 200
        assert allowed.headers["Access-Control-Allow-Origin"] == origin
        assert denied.status_code == 400
        assert "Access-Control-Allow-Origin" not in denied.headers
        fixed_length = client.post("/api/trips", content=b"x" * 1025, headers={"Origin": origin})
        chunked = client.post("/api/trips", content=iter([b"x" * 600, b"x" * 600]))
        for rejected in (fixed_length, chunked):
            assert rejected.status_code == 413
            assert rejected.json()["error"]["code"] == "request_too_large"
        assert fixed_length.headers["Access-Control-Allow-Origin"] == origin
        assert client.get("/docs").status_code == 404
        for response in (allowed, denied, fixed_length, chunked, client.get("/health")):
            assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
            assert response.headers["X-Frame-Options"] == "DENY"
            assert response.headers["X-Content-Type-Options"] == "nosniff"
            assert response.headers["Referrer-Policy"] == "no-referrer"
    with pytest.raises(ValueError, match="exact HTTP"):
        _settings(app_env="production", api_cors_origins=["*"])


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
    assert default_rate_limit_key(request, 1) == "10.0.0.4"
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
        error_event = next(
            json.loads(line.removeprefix("data: "))
            for line in stream.text.splitlines()
            if line.startswith("data: ") and '"event_type":"error"' in line
        )
        assert error_event["payload"] == {
            "stage": "graph_setup",
            "exception_class": "RuntimeError",
            "error_code": "RuntimeError",
            "status_code": None,
            "postgres_code": None,
        }
        assert result["status"] == "failed"
        assert not client.app.state.run_manager._tasks


def test_production_error_event_omits_development_diagnostics() -> None:
    def broken_factory(_settings: Settings):
        raise RuntimeError("provider internals")

    with TestClient(
        _test_app(_settings(app_env="production"), llm_factory=broken_factory)
    ) as client:
        trip_id = client.post("/api/trips", json=_request_payload()).json()["trip_id"]
        stream = client.get(f"/api/trips/{trip_id}/stream")
        error_event = next(
            json.loads(line.removeprefix("data: "))
            for line in stream.text.splitlines()
            if line.startswith("data: ") and '"event_type":"error"' in line
        )
        assert error_event["payload"] == {}
        assert "provider internals" not in stream.text


def test_stage_logger_records_postgrest_fields_and_redacts_credentials(caplog) -> None:
    caplog.set_level(logging.ERROR, logger="app.api.run_manager")
    error = SupabasePersistenceError(
        status_code=401,
        code="PGRST301",
        message="Authorization: Bearer abc.def.ghi was rejected",
        details="token=raw-user-token",
        hint="secret=raw-secret",
    )

    context = _log_stage_failure("persist_agent_logs", error)

    assert context["stage"] == "persist_agent_logs"
    assert context["exception_class"] == "SupabasePersistenceError"
    assert context["status_code"] == 401
    assert context["postgres_code"] == "PGRST301"
    assert "Authorization:" in caplog.text
    assert "[REDACTED]" in caplog.text
    assert "raw-user-token" not in caplog.text
    assert "raw-secret" not in caplog.text


def test_trip_create_stage_logs_postgrest_failure_without_response_leak(caplog) -> None:
    class FailingCreateRepository(InMemoryTripRepository):
        def create(self, record) -> None:
            del record
            raise SupabasePersistenceError(
                status_code=403,
                code="42501",
                message="trip insert rejected by row-level security",
                details="ownership check failed",
                hint="verify auth.uid()",
            )

    caplog.set_level(logging.ERROR, logger="app.api.run_manager")
    with TestClient(_test_app(_settings(), repository=FailingCreateRepository())) as client:
        response = client.post("/api/trips", json=_request_payload())

    assert response.status_code == 503
    assert "42501" not in response.text
    assert "create_trip" in caplog.text
    assert "status_code': 403" in caplog.text
    assert "ownership check failed" in caplog.text


def test_persistence_failure_keeps_graph_completed_and_warns_user() -> None:
    class FailingEventRepository(InMemoryTripRepository):
        def persist_events(self, trip_id: str, events: list[dict]) -> None:
            del trip_id, events
            raise SupabasePersistenceError(
                status_code=403,
                code="42501",
                message="new row violates row-level security policy",
                details="agent_logs insert denied",
                hint="check ownership policy",
            )

    app = _test_app(_settings(), repository=FailingEventRepository())
    with TestClient(app) as client:
        trip_id = client.post("/api/trips", json=_request_payload()).json()["trip_id"]
        stream = client.get(f"/api/trips/{trip_id}/stream")
        result = client.get(f"/api/trips/{trip_id}").json()
        assert result["status"] == "completed"
        assert result["final_plan"] is not None
        assert any("could not be" in item for item in result["final_plan"]["warnings"])
        assert "could not be" in stream.text
        assert "42501" not in stream.text
        assert "agent_logs insert denied" not in stream.text


def test_background_run_retains_the_callers_access_token_for_its_writes() -> None:
    class TokenTrackingRepository(InMemoryTripRepository):
        def __init__(self) -> None:
            super().__init__()
            self.forwarded_tokens: list[str] = []
            self.write_tokens: list[str] = []

        def for_access_token(self, token: str):
            self.forwarded_tokens.append(token)
            self.current_access_token = token
            return self

        def persist_plan(self, trip_id, final_plan) -> None:
            self.write_tokens.append(self.current_access_token)
            super().persist_plan(trip_id, final_plan)

        def persist_events(self, trip_id, events) -> None:
            self.write_tokens.append(self.current_access_token)
            super().persist_events(trip_id, events)

    repository = TokenTrackingRepository()
    with TestClient(_test_app(_settings(), repository=repository)) as client:
        trip_id = client.post("/api/trips", json=_request_payload()).json()["trip_id"]
        _wait_until_done(client, trip_id)

    assert repository.forwarded_tokens
    assert set(repository.forwarded_tokens) == {"test-access-token"}
    assert repository.write_tokens
    assert set(repository.write_tokens) == {"test-access-token"}


def test_scoped_write_failure_never_falls_back_to_unscoped_repository(caplog) -> None:
    class AuthScopedRepository(InMemoryTripRepository):
        def __init__(self, token: str = "", backing: InMemoryTripRepository | None = None) -> None:
            super().__init__()
            self.access_token = token
            if backing is not None:
                self._records = backing._records
                self._lock = backing._lock

        def for_access_token(self, token: str):
            return AuthScopedRepository(token, self)

        def update(self, trip_id, *, status=None, final_plan=None):
            if not self.access_token:
                raise RuntimeError("missing user JWT")
            if final_plan is not None:
                raise SupabasePersistenceError(
                    status_code=403,
                    code="42501",
                    message="final plan update denied",
                )
            return super().update(trip_id, status=status, final_plan=final_plan)

        def persist_events(self, trip_id, events) -> None:
            raise SupabasePersistenceError(
                status_code=403,
                code="42501",
                message="agent log insert denied",
            )

    caplog.set_level(logging.ERROR, logger="app.api.run_manager")
    repository = AuthScopedRepository()
    with TestClient(_test_app(_settings(), repository=repository)) as client:
        trip_id = client.post("/api/trips", json=_request_payload()).json()["trip_id"]
        stream = client.get(f"/api/trips/{trip_id}/stream")
        result = client.get(f"/api/trips/{trip_id}").json()

    assert result["status"] == "completed"
    assert result["final_plan"] is not None
    assert "event: done\n" in stream.text
    assert "event: error\n" not in stream.text
    assert "persist_final_plan" in caplog.text
    assert "persist_agent_logs" in caplog.text
    assert "missing user JWT" not in caplog.text


@pytest.mark.parametrize(
    "failed_stage",
    ["persist_final_plan", "persist_itinerary_items", "status_update", "persist_agent_logs"],
)
def test_each_final_persistence_stage_is_non_blocking_and_logged(
    failed_stage: str, caplog: pytest.LogCaptureFixture
) -> None:
    class StageFailureRepository(InMemoryTripRepository):
        @staticmethod
        def fail() -> None:
            raise SupabasePersistenceError(
                status_code=403,
                code="42501",
                message="row level security denied",
                details="test stage failure",
                hint="check policy",
            )

        def persist_plan(self, trip_id, final_plan) -> None:
            if failed_stage == "persist_final_plan":
                self.fail()
            super().persist_plan(trip_id, final_plan)

        def persist_itinerary_items(self, trip_id, final_plan) -> None:
            if failed_stage == "persist_itinerary_items":
                self.fail()
            super().persist_itinerary_items(trip_id, final_plan)

        def update(self, trip_id, *, status=None, final_plan=None):
            if failed_stage == "status_update" and status not in {None, "running"}:
                self.fail()
            return super().update(trip_id, status=status, final_plan=final_plan)

        def persist_events(self, trip_id, events) -> None:
            if failed_stage == "persist_agent_logs":
                self.fail()
            return super().persist_events(trip_id, events)

    caplog.set_level(logging.ERROR, logger="app.api.run_manager")
    app = _test_app(_settings(), repository=StageFailureRepository())
    with TestClient(app) as client:
        trip_id = client.post("/api/trips", json=_request_payload()).json()["trip_id"]
        stream = client.get(f"/api/trips/{trip_id}/stream")
        result = client.get(f"/api/trips/{trip_id}").json()

    assert result["status"] == "completed"
    assert result["final_plan"] is not None
    assert any("could not be" in warning for warning in result["final_plan"]["warnings"])
    assert "event: done\n" in stream.text
    assert "event: error\n" not in stream.text
    assert failed_stage in caplog.text
    assert "42501" in caplog.text
    assert "test stage failure" in caplog.text
    detail = result["final_plan"]["development_details"][0]
    assert detail["stage"] == failed_stage
    assert detail["status_code"] == 403
    assert detail["postgres_code"] == "42501"
    assert detail["message"] == "row level security denied"
    assert detail["details"] == "test stage failure"
    assert detail["hint"] == "check policy"


def test_production_trip_read_hides_persisted_development_diagnostics() -> None:
    from app.api.run_manager import TripRunManager
    from app.repositories.trips import TripRecord
    from app.schemas.plan import FinalPlan
    from app.schemas.trip_request import TripRequest

    request = TripRequest.model_validate(_request_payload())
    record = TripRecord(
        trip_id="d1f307efe7df46fcbad157fc00c7a0e8",
        user_id="73c23cae-8dd4-4d7b-8112-41d898fb5212",
        request=request,
        final_plan=FinalPlan(
            trip_id="d1f307efe7df46fcbad157fc00c7a0e8",
            status="completed", currency="INR", summary="Saved trip.",
            development_details=[{"stage": "persist_agent_logs", "message": "test detail"}],
        ),
    )
    manager = TripRunManager(_settings(app_env="production"))
    public = manager._public_record(record)
    assert public is not None and public.final_plan is not None
    assert public.final_plan.development_details == []
    assert record.final_plan is not None
    assert record.final_plan.development_details


def test_running_status_persistence_failure_does_not_stop_graph(caplog) -> None:
    class FailingRunningStatusRepository(InMemoryTripRepository):
        def update(self, trip_id, *, status=None, final_plan=None):
            if status == "running":
                raise SupabasePersistenceError(
                    status_code=403,
                    code="42501",
                    message="running status write denied",
                )
            return super().update(trip_id, status=status, final_plan=final_plan)

    caplog.set_level(logging.ERROR, logger="app.api.run_manager")
    app = _test_app(_settings(), repository=FailingRunningStatusRepository())
    with TestClient(app) as client:
        trip_id = client.post("/api/trips", json=_request_payload()).json()["trip_id"]
        result = _wait_until_done(client, trip_id)

    assert result["status"] == "completed"
    assert result["final_plan"] is not None
    assert "status_running" in caplog.text
