"""Explicit stress fixtures; never mixed into natural workload quality metrics."""

from app.llm.client import FlightSelection
from app.llm.fake import FakeLLM
from app.providers.base import ProviderError
from app.providers.registry import ProviderBundle


class FaultProxy:
    def __init__(self, delegate, method, mode, transient):
        self.delegate, self.method, self.mode, self.transient = delegate, method, mode, transient
        self.calls = 0

    def __getattr__(self, name):
        if name != self.method:
            return getattr(self.delegate, name)

        def call(*args, **kwargs):
            self.calls += 1
            # The probe succeeds. Faults start at the first worker call so this
            # suite actually measures the worker retry policy, not probe poisoning.
            fault = self.calls == 2 if self.transient else self.calls >= 2
            if fault:
                if self.mode == "empty":
                    return []
                raise ProviderError("eval", self.mode, "Injected evaluation fault")
            return getattr(self.delegate, name)(*args, **kwargs)

        return call


def fault_bundle(bundle, mode, transient):
    return ProviderBundle(
        FaultProxy(bundle.flights, "search_flights", mode, transient),
        FaultProxy(bundle.stays, "search_stays", mode, transient),
        FaultProxy(bundle.places, "search_activities", mode, transient),
    )


class SlowFlightLLM(FakeLLM):
    """Delay compliance for N worker calls to test real graph revision bounds."""

    def __init__(self, delay):
        super().__init__()
        self.delay, self.flight_calls = delay, 0

    def select_flight(self, request, candidates, ceiling_minor, avoid_ids=None):
        self.flight_calls += 1
        self._record_fake_metric("eval.scripted.flight")
        key = (
            (lambda c: -c.price_minor)
            if self.flight_calls <= self.delay
            else (lambda c: c.price_minor)
        )
        chosen = min(candidates, key=key)
        return FlightSelection(
            ranked_ids=[chosen.id], rationale="Explicit delayed-compliance stress fixture"
        )
