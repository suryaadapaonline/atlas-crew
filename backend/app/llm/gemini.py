"""Gemini implementation of the LLMClient protocol."""

from __future__ import annotations

import random
import time
from collections.abc import Callable
from threading import Lock
from typing import Any, TypeVar

import httpx
from google import genai
from google.genai import types
from google.genai.errors import ClientError, ServerError
from pydantic import BaseModel, ValidationError

from app.config import Settings, get_settings
from app.llm.client import (
    ActivitySelection,
    AllocationWeights,
    FlightSelection,
    NarrativeSummary,
    StaySelection,
)
from app.llm.errors import (
    LLMBudgetExceededError,
    LLMRateLimitError,
    LLMRequestRejectedError,
    LLMTimeoutError,
    LLMTransientError,
    LLMValidationError,
)
from app.llm.prompts.activity import build_activity_prompt
from app.llm.prompts.flight import build_flight_prompt
from app.llm.prompts.manager_finalize import build_finalize_prompt
from app.llm.prompts.manager_plan import build_manager_plan_prompt
from app.llm.prompts.optimizer import build_optimizer_prompt
from app.llm.prompts.stay import build_stay_prompt
from app.llm.quota import check_quota
from app.schemas.candidates import ActivityCandidate, FlightCandidate, StayCandidate
from app.schemas.events import LLMMetrics
from app.schemas.plan import (
    BudgetReport,
    CategoryAllocation,
    FeasibilityResult,
    OptimizerAdvice,
    RevisionRecord,
    TripStatus,
)
from app.schemas.trip_request import TripRequest

T = TypeVar("T", bound=BaseModel)


class GeminiClient:
    """Real Gemini client with structured output, repair retries, and run guardrails."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        sdk_client: Any | None = None,
        user_id: str | None = None,
        sleeper: Callable[[float], None] = time.sleep,
        jitter: Callable[[float], float] | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._user_id = user_id or "cli"
        self._lock = Lock()
        self.limit_warning: str | None = None
        self._client = sdk_client or genai.Client(
            api_key=self.settings.gemini_api_key.get_secret_value(),
            http_options=types.HttpOptions(retry_options=types.HttpRetryOptions(attempts=1)),
        )
        self._track_daily = sdk_client is None or user_id is not None
        self._sleeper = sleeper
        self._jitter = jitter or random.uniform
        self._metrics: list[LLMMetrics] = []
        self._call_count = 0
        self._token_count = 0

    def get_metrics(self) -> list[LLMMetrics]:
        return list(self._metrics)

    def get_call_count(self) -> int:
        """Return the number of API calls attempted, including failed attempts."""
        return self._call_count

    def _reserve_api_call(self) -> None:
        with self._lock:
            try:
                if self._call_count >= self.settings.llm_max_calls_per_run:
                    raise LLMBudgetExceededError("Per-run LLM call cap exceeded.")
                if self._track_daily or self.settings.gemini_disabled:
                    check_quota(self.settings, self._user_id, reserve=True)
            except LLMBudgetExceededError as exc:
                self.limit_warning = str(exc)
                raise
            self._call_count += 1

    def _is_daily_quota_error(self, exc: ClientError) -> bool:
        marker = (str(exc) + " " + repr(getattr(exc, "response_json", {}))).lower()
        return (
            getattr(exc, "code", None) == 429
            and (
                "daily" in marker
                or "per day" in marker
                or "quota exceeded" in marker
                and "limit: 0" in marker
            )
        )

    def _parse_response(self, response: Any, schema: type[T]) -> T:
        text = getattr(response, "text", None)
        if not text:
            raise LLMValidationError("Gemini returned no text for structured output.")
        return schema.model_validate_json(text)

    def _record_metrics(self, response: Any, model: str, prompt_version: str, latency_ms: int) -> None:
        usage = getattr(response, "usage_metadata", None)
        tokens_in = int(getattr(usage, "prompt_token_count", 0) or 0)
        tokens_out = int(getattr(usage, "candidates_token_count", 0) or 0)
        total = tokens_in + tokens_out
        self._token_count += total
        if self._token_count > self.settings.llm_max_tokens_per_run:
            raise LLMBudgetExceededError("Per-run LLM token cap exceeded.")
        self._metrics.append(
            LLMMetrics(
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                latency_ms=latency_ms,
                model=model,
                prompt_version=prompt_version,
            )
        )

    def generate_structured_output(
        self,
        *,
        model: str,
        prompt_version: str,
        user_prompt: str,
        schema: type[T],
        system_instruction: str = "",
    ) -> T:
        """Generate a structured response through the shared retry and cap path."""
        return self._generate(
            model=model,
            prompt_version=prompt_version,
            system_instruction=system_instruction,
            user_prompt=user_prompt,
            schema=schema,
        )

    def _generate_response(
        self,
        *,
        model: str,
        system_instruction: str,
        user_prompt: str,
        schema: type[T],
    ) -> tuple[Any, int]:
        """Make a counted API call with bounded retries for transient failures."""
        for attempt in range(self.settings.llm_max_retries + 1):
            self._reserve_api_call()
            started = time.perf_counter()
            try:
                response = self._client.models.generate_content(
                    model=model,
                    contents=user_prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=system_instruction,
                        response_mime_type="application/json",
                        response_schema=schema,
                        http_options=types.HttpOptions(
                            timeout=int(self.settings.llm_timeout_seconds * 1000)
                        ),
                    ),
                )
            except ServerError as exc:
                if attempt < self.settings.llm_max_retries:
                    self._backoff(attempt)
                    continue
                raise LLMTransientError(str(exc)) from exc
            except ClientError as exc:
                code = getattr(exc, "code", None)
                if code == 429:
                    if self._is_daily_quota_error(exc):
                        raise LLMRateLimitError(
                            f"daily quota exhausted for model {model}", retryable=False
                        ) from exc
                    if attempt < self.settings.llm_max_retries:
                        self._backoff(attempt)
                        continue
                    raise LLMRateLimitError(str(exc)) from exc
                if code in (503, 504) and attempt < self.settings.llm_max_retries:
                    self._backoff(attempt)
                    continue
                if isinstance(code, int) and 400 <= code < 500:
                    if code == 404:
                        message = (
                            f"model {model} not found, check LLM_FAST_MODEL or "
                            "LLM_MANAGER_MODEL in .env"
                        )
                    else:
                        message = f"Gemini rejected request for model {model} (HTTP {code}): {exc}"
                    raise LLMRequestRejectedError(message) from exc
                raise LLMTransientError(str(exc)) from exc
            except (httpx.TimeoutException, TimeoutError) as exc:
                if attempt < self.settings.llm_max_retries:
                    self._backoff(attempt)
                    continue
                raise LLMTimeoutError(str(exc) or type(exc).__name__) from exc
            except Exception as exc:
                raise LLMTransientError(str(exc)) from exc

            latency_ms = max(0, int((time.perf_counter() - started) * 1000))
            return response, latency_ms

        raise LLMTransientError("Gemini request exhausted retry attempts.")

    def _generate(
        self,
        *,
        model: str,
        prompt_version: str,
        system_instruction: str,
        user_prompt: str,
        schema: type[T],
        repair_feedback: str | None = None,
    ) -> T:
        response, latency_ms = self._generate_response(
            model=model,
            system_instruction=system_instruction,
            user_prompt=user_prompt,
            schema=schema,
        )
        self._record_metrics(response, model, prompt_version, latency_ms)
        try:
            return self._parse_response(response, schema)
        except (LLMValidationError, ValidationError) as exc:
            if repair_feedback is not None:
                raise LLMValidationError(str(exc)) from exc
            return self._generate_with_repair(
                model=model,
                prompt_version=prompt_version,
                system_instruction=system_instruction,
                user_prompt=user_prompt,
                schema=schema,
                validation_error=exc,
            )

    def _generate_with_repair(
        self,
        *,
        model: str,
        prompt_version: str,
        system_instruction: str,
        user_prompt: str,
        schema: type[T],
        validation_error: Exception,
    ) -> T:
        repair_prompt = (
            f"{user_prompt}\n\nPREVIOUS RESPONSE VALIDATION FAILED: {validation_error}\n"
            "Return corrected JSON matching the Pydantic output schema exactly."
        )
        response, latency_ms = self._generate_response(
            model=model,
            system_instruction=system_instruction,
            user_prompt=repair_prompt,
            schema=schema,
        )
        self._record_metrics(response, model, prompt_version, latency_ms)
        try:
            return self._parse_response(response, schema)
        except (LLMValidationError, ValidationError) as exc:
            raise LLMValidationError(str(exc)) from exc

    def _backoff(self, attempt: int) -> None:
        base = min(8.0, 0.25 * (2**attempt))
        delay = base * (0.5 + self._jitter(0.0, 1.0))
        self._sleeper(delay)

    def propose_allocation_weights(self, request: TripRequest, feasibility: FeasibilityResult) -> AllocationWeights:
        system, prompt = build_manager_plan_prompt(request, feasibility)
        return self._generate(
            model=self.settings.llm_manager_model,
            prompt_version="manager_plan.v1",
            system_instruction=system,
            user_prompt=prompt,
            schema=AllocationWeights,
        )

    def select_flight(self, request: TripRequest, candidates: list[FlightCandidate], ceiling_minor: int, avoid_ids: list[str] | None = None) -> FlightSelection:
        system, prompt = build_flight_prompt(request, candidates, ceiling_minor, avoid_ids)
        return self._generate(
            model=self.settings.llm_fast_model,
            prompt_version="flight.v1",
            system_instruction=system,
            user_prompt=prompt,
            schema=FlightSelection,
        )

    def select_stay(self, request: TripRequest, candidates: list[StayCandidate], ceiling_minor: int, avoid_ids: list[str] | None = None) -> StaySelection:
        system, prompt = build_stay_prompt(request, candidates, ceiling_minor, avoid_ids)
        return self._generate(
            model=self.settings.llm_fast_model,
            prompt_version="stay.v1",
            system_instruction=system,
            user_prompt=prompt,
            schema=StaySelection,
        )

    def curate_activities(self, request: TripRequest, candidates: list[ActivityCandidate], ceiling_minor: int, avoid_ids: list[str] | None = None, repair_feedback: str | None = None) -> ActivitySelection:
        system, prompt = build_activity_prompt(request, candidates, ceiling_minor, avoid_ids, repair_feedback)
        return self._generate(
            model=self.settings.llm_fast_model,
            prompt_version="activity.v1",
            system_instruction=system,
            user_prompt=prompt,
            schema=ActivitySelection,
        )

    def advise_budget_revision(self, request: TripRequest, report: BudgetReport, allocation: CategoryAllocation, feasibility: FeasibilityResult, revision_no: int) -> OptimizerAdvice:
        system, prompt = build_optimizer_prompt(request, report, allocation, feasibility, revision_no)
        return self._generate(
            model=self.settings.llm_manager_model,
            prompt_version="optimizer.v1",
            system_instruction=system,
            user_prompt=prompt,
            schema=OptimizerAdvice,
        )

    def summarize_plan(self, request: TripRequest, status: TripStatus, selected_flight: FlightCandidate | None, selected_stay: StayCandidate | None, budget_report: BudgetReport | None, revision_history: list[RevisionRecord]) -> str:
        system, prompt = build_finalize_prompt(request, status, selected_flight, selected_stay, budget_report, revision_history)
        parsed = self._generate(
            model=self.settings.llm_manager_model,
            prompt_version="manager_finalize.v1",
            system_instruction=system,
            user_prompt=prompt,
            schema=NarrativeSummary,
        )
        return parsed.summary
