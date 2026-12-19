"""Typed LLM client exceptions for structured validation, resilience, and caps."""


class LLMError(RuntimeError):
    """Base typed exception raised by LLMClient implementations."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable


class LLMValidationError(LLMError):
    """Raised when structured JSON parsing/schema validation fails after repair retry."""

    def __init__(self, message: str) -> None:
        super().__init__("llm_validation", message, retryable=True)


class LLMTimeoutError(LLMError):
    """Raised when an LLM request exceeds the configured timeout."""

    def __init__(self, message: str) -> None:
        super().__init__("llm_timeout", message, retryable=True)


class LLMRateLimitError(LLMError):
    """Raised when Gemini returns HTTP 429 / quota exhaustion after backoff retries."""

    def __init__(self, message: str, *, retryable: bool = True) -> None:
        super().__init__("llm_rate_limit", message, retryable=retryable)


class LLMRequestRejectedError(LLMError):
    """Raised when the provider rejects a request with a permanent client error."""

    def __init__(self, message: str) -> None:
        super().__init__("llm_request_rejected", message, retryable=False)


class LLMTransientError(LLMError):
    """Raised on transient 5xx / network errors after backoff retries."""

    def __init__(self, message: str) -> None:
        super().__init__("llm_transient", message, retryable=True)


class LLMBudgetExceededError(LLMError):
    """Raised when per-run LLM call or token guardrails are exceeded."""

    def __init__(self, message: str) -> None:
        super().__init__("llm_budget_exceeded", message, retryable=False)
