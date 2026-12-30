"""Unit tests for planner settings."""

import pytest
from pydantic import ValidationError

from app.config import Settings


def test_max_revisions_accepts_three(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MAX_REVISIONS", "3")

    assert Settings(_env_file=None).max_revisions == 3


@pytest.mark.parametrize("value", ["4", "5"])
def test_max_revisions_rejects_values_above_three(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("MAX_REVISIONS", value)

    with pytest.raises(ValidationError, match="max_revisions"):
        Settings(_env_file=None)
