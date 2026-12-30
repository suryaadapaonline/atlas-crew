"""Unit tests for GeminiClient using a mocked SDK."""

from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import httpx
import pytest
from google.genai.errors import ClientError, ServerError

from app.config import Settings
from app.llm.errors import (
    LLMBudgetExceededError,
    LLMRateLimitError,
    LLMRequestRejectedError,
    LLMTimeoutError,
    LLMValidationError,
)
from app.llm.gemini import GeminiClient
from app.llm.quota import check_quota
from app.schemas.plan import FeasibilityResult
from app.schemas.trip_request import TripPreferences, TripRequest


def _request() -> TripRequest:
    return TripRequest.model_validate(
        {
            "origin": "Bengaluru",
            "destination": "Goa",
            "start_date": "2026-07-01",
            "end_date": "2026-07-05",
            "travelers": 1,
            "budget_minor": 100000,
            "currency": "INR",
            "preferences": TripPreferences().model_dump(),
        },
        context={"today": __import__("datetime").date(2026, 6, 1)},
    )


def _feasibility() -> FeasibilityResult:
    return FeasibilityResult(
        feasible=True,
        floor_cost_minor=50000,
        min_flight_minor=20000,
        min_stay_minor=20000,
        min_activity_minor=5000,
        min_daily_living_minor=5000,
        shortfall_minor=0,
        tight_budget=False,
    )


def _response(text: str) -> SimpleNamespace:
    return SimpleNamespace(
        text=text,
        usage_metadata=SimpleNamespace(prompt_token_count=10, candidates_token_count=5),
    )


class MockModels:
    def __init__(self, responses):
        self.responses = iter(responses)

    def generate_content(self, **kwargs):
        item = next(self.responses)
        if isinstance(item, Exception):
            raise item
        return item


class MockSDK:
    def __init__(self, responses):
        self.models = MockModels(responses)


def _settings(**overrides) -> Settings:
    values = {
        "gemini_api_key": "test-key",
        "llm_max_retries": 2,
        "llm_max_calls_per_run": 24,
        "llm_max_tokens_per_run": 10000,
        "llm_timeout_seconds": 1,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def test_timeout_setting_defaults_to_60_seconds_and_accepts_override():
    assert Settings(_env_file=None).llm_timeout_seconds == 60.0
    assert Settings(_env_file=None, llm_timeout_seconds=12.0).llm_timeout_seconds == 12.0


def test_daily_quota_counts_retry_and_repair_attempts_across_clients(tmp_path):
    settings = _settings(gemini_usage_db=tmp_path / "usage.sqlite3", gemini_daily_calls=3)
    client = GeminiClient(
        settings, user_id="guest", sleeper=lambda _: None,
        sdk_client=MockSDK([
            ServerError(503, {"error": {"message": "temporary"}}),
            _response("not-json"),
            _response('{"flights_pct":40,"stay_pct":35,"activities_pct":25,"rationale":"repaired"}'),
        ]),
    )
    assert client.propose_allocation_weights(_request(), _feasibility()).rationale == "repaired"
    assert client.get_call_count() == 3
    restarted = GeminiClient(settings, user_id="different-user", sdk_client=MockSDK([]))
    with pytest.raises(LLMBudgetExceededError, match="Daily Gemini limit"):
        restarted.propose_allocation_weights(_request(), _feasibility())
    assert restarted.get_call_count() == 0


def test_quota_reservations_are_atomic_for_concurrent_workers(tmp_path):
    settings = _settings(
        gemini_usage_db=tmp_path / "usage.sqlite3", gemini_daily_calls=5, gemini_user_daily_calls=2,
    )

    def reserve(owner):
        try:
            check_quota(settings, owner, reserve=True)
        except LLMBudgetExceededError:
            return False
        return True

    with ThreadPoolExecutor(max_workers=8) as pool:
        assert sum(pool.map(reserve, ["guest"] * 8)) == 2
        assert sum(pool.map(reserve, map(str, range(8)))) == 3


def test_kill_switch_prevents_any_sdk_attempt():
    client = GeminiClient(_settings(gemini_disabled=True), sdk_client=MockSDK([]))
    with pytest.raises(LLMBudgetExceededError, match="disabled"):
        client.propose_allocation_weights(_request(), _feasibility())
    assert client.get_call_count() == 0


def test_valid_structured_response():
    sdk = MockSDK([_response('{"flights_pct":40,"stay_pct":35,"activities_pct":25,"rationale":"ok"}')])
    client = GeminiClient(_settings(), sdk_client=sdk)

    result = client.propose_allocation_weights(_request(), _feasibility())

    assert result.flights_pct == 40
    assert len(client.get_metrics()) == 1


def test_invalid_json_then_successful_repair():
    sdk = MockSDK([
        _response("not-json"),
        _response('{"flights_pct":40,"stay_pct":35,"activities_pct":25,"rationale":"repaired"}'),
    ])
    client = GeminiClient(_settings(), sdk_client=sdk)

    result = client.propose_allocation_weights(_request(), _feasibility())

    assert result.rationale == "repaired"


def test_repair_failure_raises_typed_error():
    sdk = MockSDK([_response("not-json"), _response("still-not-json")])
    client = GeminiClient(_settings(), sdk_client=sdk)

    with pytest.raises(LLMValidationError):
        client.propose_allocation_weights(_request(), _feasibility())


def test_429_backoff_then_success():
    sdk = MockSDK([
        ClientError(429, {"error": {"message": "quota"}}),
        _response('{"flights_pct":40,"stay_pct":35,"activities_pct":25,"rationale":"ok"}'),
    ])
    delays = []
    client = GeminiClient(
        _settings(llm_max_retries=1),
        sdk_client=sdk,
        sleeper=delays.append,
        jitter=lambda low, high: 0.5,
    )

    result = client.propose_allocation_weights(_request(), _feasibility())

    assert result.flights_pct == 40
    assert delays


def test_empty_read_timeout_is_retried_by_type():
    sdk = MockSDK([
        httpx.ReadTimeout(""),
        _response('{"flights_pct":40,"stay_pct":35,"activities_pct":25,"rationale":"ok"}'),
    ])
    delays = []
    client = GeminiClient(
        _settings(llm_max_retries=1),
        sdk_client=sdk,
        sleeper=delays.append,
        jitter=lambda low, high: 0.5,
    )

    result = client.propose_allocation_weights(_request(), _feasibility())

    assert result.flights_pct == 40
    assert client.get_call_count() == 2
    assert len(delays) == 1


def test_504_then_success_is_retried():
    sdk = MockSDK([
        ServerError(504, {"error": {"message": "deadline exceeded"}}),
        _response('{"flights_pct":40,"stay_pct":35,"activities_pct":25,"rationale":"ok"}'),
    ])
    delays = []
    client = GeminiClient(
        _settings(llm_max_retries=1),
        sdk_client=sdk,
        sleeper=delays.append,
        jitter=lambda low, high: 0.5,
    )

    result = client.propose_allocation_weights(_request(), _feasibility())

    assert result.flights_pct == 40
    assert client.get_call_count() == 2
    assert len(delays) == 1


def test_schema_repair_call_retries_503_and_counts_each_attempt():
    sdk = MockSDK([
        _response("not-json"),
        ServerError(503, {"error": {"message": "high demand"}}),
        _response('{"flights_pct":40,"stay_pct":35,"activities_pct":25,"rationale":"repaired"}'),
    ])
    delays = []
    client = GeminiClient(
        _settings(llm_max_retries=1),
        sdk_client=sdk,
        sleeper=delays.append,
        jitter=lambda low, high: 0.5,
    )

    result = client.propose_allocation_weights(_request(), _feasibility())

    assert result.rationale == "repaired"
    assert client.get_call_count() == 3
    assert len(delays) == 1


def test_retry_attempt_consumes_remaining_call_cap():
    client = GeminiClient(
        _settings(llm_max_retries=1, llm_max_calls_per_run=1),
        sdk_client=MockSDK([
            ServerError(503, {"error": {"message": "high demand"}}),
        ]),
        sleeper=lambda delay: None,
        jitter=lambda low, high: 0.5,
    )

    with pytest.raises(LLMBudgetExceededError):
        client.propose_allocation_weights(_request(), _feasibility())

    assert client.get_call_count() == 1


def test_timeout_raises_typed_error():
    sdk = MockSDK([TimeoutError("request timed out")])
    client = GeminiClient(_settings(llm_max_retries=0), sdk_client=sdk)

    with pytest.raises(LLMTimeoutError):
        client.propose_allocation_weights(_request(), _feasibility())


def test_per_run_call_cap_exceeded():
    client = GeminiClient(_settings(llm_max_calls_per_run=1), sdk_client=MockSDK([
        _response('{"flights_pct":40,"stay_pct":35,"activities_pct":25,"rationale":"first"}')
    ]))

    client.propose_allocation_weights(_request(), _feasibility())
    with pytest.raises(LLMBudgetExceededError):
        client.propose_allocation_weights(_request(), _feasibility())


def test_daily_quota_error_is_not_retried():
    error = ClientError(
        429,
        {"error": {"message": "Daily quota exceeded for this project", "status": "RESOURCE_EXHAUSTED"}},
    )
    delays = []
    client = GeminiClient(
        _settings(llm_max_retries=3),
        sdk_client=MockSDK([error]),
        sleeper=delays.append,
        jitter=lambda low, high: 0.5,
    )

    with pytest.raises(LLMRateLimitError) as exc_info:
        client.propose_allocation_weights(_request(), _feasibility())

    assert delays == []
    assert exc_info.value.retryable is False
    assert str(exc_info.value) == "daily quota exhausted for model gemini-3.8-flash"


def test_unknown_model_is_permanent_and_suggests_environment_settings():
    delays = []
    client = GeminiClient(
        _settings(llm_max_retries=3),
        sdk_client=MockSDK([
            ClientError(404, {"error": {"message": "model not found"}}),
        ]),
        sleeper=delays.append,
        jitter=lambda low, high: 0.5,
    )

    with pytest.raises(LLMRequestRejectedError) as exc_info:
        client.propose_allocation_weights(_request(), _feasibility())

    assert exc_info.value.retryable is False
    assert str(exc_info.value) == (
        "model gemini-3.8-flash not found, check LLM_FAST_MODEL or "
        "LLM_MANAGER_MODEL in .env"
    )
    assert delays == []
    assert client.get_call_count() == 1


def test_other_four_xx_client_errors_are_permanent():
    client = GeminiClient(
        _settings(llm_max_retries=3),
        sdk_client=MockSDK([
            ClientError(400, {"error": {"message": "invalid request"}}),
        ]),
        sleeper=lambda delay: pytest.fail("4xx client errors must not be retried"),
    )

    with pytest.raises(LLMRequestRejectedError) as exc_info:
        client.propose_allocation_weights(_request(), _feasibility())

    assert exc_info.value.retryable is False
    assert "HTTP 400" in str(exc_info.value)
    assert client.get_call_count() == 1


def test_backoff_attempt_counts_toward_call_cap():
    sdk = MockSDK([ClientError(429, {"error": {"message": "quota"}})])
    client = GeminiClient(
        _settings(llm_max_retries=1, llm_max_calls_per_run=1),
        sdk_client=sdk,
        sleeper=lambda delay: None,
        jitter=lambda low, high: 0.5,
    )

    with pytest.raises(LLMBudgetExceededError):
        client.propose_allocation_weights(_request(), _feasibility())


def test_repair_attempt_counts_toward_call_cap():
    sdk = MockSDK([_response("not-json")])
    client = GeminiClient(
        _settings(llm_max_calls_per_run=1),
        sdk_client=sdk,
    )

    with pytest.raises(LLMBudgetExceededError):
        client.propose_allocation_weights(_request(), _feasibility())


def test_per_run_token_cap_exceeded():
    response = _response('{"flights_pct":40,"stay_pct":35,"activities_pct":25,"rationale":"ok"}')
    response.usage_metadata.prompt_token_count = 600
    response.usage_metadata.candidates_token_count = 500
    client = GeminiClient(_settings(llm_max_tokens_per_run=1000), sdk_client=MockSDK([response]))

    with pytest.raises(LLMBudgetExceededError):
        client.propose_allocation_weights(_request(), _feasibility())
