"""Evaluation coverage and measurement semantics; no network."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import pytest
from evals.run import canonical, execute, metrics
from evals.scenarios import CITIES, generate
from scripts.eval_gemini_sample import SampleClient

from app.config import Settings
from app.llm.errors import LLMBudgetExceededError


def test_seeded_scenarios_cover_cities_and_tiers():
    rows = generate()
    assert canonical(rows) == canonical(generate())
    assert len(rows) == 300
    assert {r["request"]["destination"] for r in rows} == set(CITIES)
    assert len({r["tier"] for r in rows}) == 7
    assert {r["request"]["travelers"] for r in rows} == {1, 2, 3, 4}
    assert {r["request"]["preferences"]["pace"] for r in rows} == {"relaxed", "balanced", "packed"}
    for row in rows:
        assert (row["request"]["budget_minor"] < row["floor"]) == (row["tier"] == "below_floor")


def test_real_graph_eval_is_repeatable_and_metrics_handle_infeasible():
    scenario = generate(1)[0]
    first, _ = execute(scenario)
    second, _ = execute(scenario)
    assert canonical(first) == canonical(second)
    assert first["status"] == "infeasible"
    measured = metrics([first])
    assert measured["precision"] == measured["recall"] == 1
    assert measured["budget_adherence"] is None


def test_live_sample_cap_and_quota_guard_prevent_extra_attempts():
    client = SampleClient(Settings(_env_file=None, llm_max_calls_per_run=1), sdk_client=object())
    client._reserve_api_call()
    with pytest.raises(LLMBudgetExceededError):
        client._reserve_api_call()
    assert client.get_call_count() == 1
    client.quota_exhausted = True
    with pytest.raises(LLMBudgetExceededError):
        client._reserve_api_call()
    assert client.get_call_count() == 1
