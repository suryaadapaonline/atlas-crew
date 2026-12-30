"""Opt-in, capped live sample. Never invoked by tests or CI."""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evals.run import canonical, execute, metrics, percentile
from evals.scenarios import generate

from app.config import get_settings
from app.llm.gemini import GeminiClient


class SampleClient(GeminiClient):
    quota_exhausted = False

    def _is_daily_quota_error(self, exc):
        exhausted = super()._is_daily_quota_error(exc)
        self.quota_exhausted = self.quota_exhausted or exhausted
        return exhausted

    def _reserve_api_call(self):
        if self.quota_exhausted:
            from app.llm.errors import LLMBudgetExceededError

            raise LLMBudgetExceededError("Sample stopped after daily quota exhaustion.")
        return super()._reserve_api_call()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenarios", type=int, default=5)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--call-cap", type=int, default=60)
    args = parser.parse_args()
    if not 1 <= args.scenarios <= 20 or args.call_cap < 1:
        parser.error("Use 1 to 20 scenarios and a positive call cap")
    settings = get_settings().model_copy(update={"llm_max_calls_per_run": args.call_cap})
    client = SampleClient(settings)
    rows, timings, calls = [], [], []
    print(
        f"SMALL LIVE SAMPLE: fast={settings.llm_fast_model}, manager={settings.llm_manager_model}"
    )
    for scenario in generate(args.scenarios, args.seed):
        before = client.get_call_count()
        row, elapsed = execute(scenario, llm=client)
        rows.append(row)
        timings.append(elapsed)
        calls.append(client.get_call_count() - before)
        if client.quota_exhausted or client.get_call_count() >= args.call_cap:
            break
    print(
        canonical(
            {
                "label": "small live sample",
                "metrics": metrics(rows),
                "calls_per_plan": calls,
                "total_calls": client.get_call_count(),
                "quota_exhausted": client.quota_exhausted,
                "latency_p50": percentile(timings, 0.5),
                "latency_p95": percentile(timings, 0.95),
            }
        )
    )


if __name__ == "__main__":
    main()
