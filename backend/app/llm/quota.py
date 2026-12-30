"""Atomic UTC-day Gemini attempt accounting shared by runs on one host."""

import sqlite3
from contextlib import closing
from datetime import UTC, datetime

from app.config import Settings
from app.llm.errors import LLMBudgetExceededError


def check_quota(settings: Settings, user_id: str, *, reserve: bool = False) -> None:
    """Preflight for admission, then reserve again immediately before each SDK attempt."""
    if settings.gemini_disabled:
        raise LLMBudgetExceededError("Gemini is disabled. Use demo mode instead.")
    try:
        with closing(sqlite3.connect(settings.gemini_usage_db)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            day = datetime.now(UTC).date().isoformat()
            db.execute(
                "CREATE TABLE IF NOT EXISTS usage (day TEXT, owner TEXT, calls INTEGER, "
                "PRIMARY KEY(day, owner))"
            )
            db.execute("DELETE FROM usage WHERE day < ?", (day,))
            total, personal = db.execute(
                "SELECT coalesce(sum(calls), 0), "
                "coalesce(sum(CASE WHEN owner = ? THEN calls END), 0) FROM usage WHERE day = ?",
                (user_id, day),
            ).fetchone()
            if total >= settings.gemini_daily_calls or personal >= settings.gemini_user_daily_calls:
                raise LLMBudgetExceededError("Daily Gemini limit reached. Use demo mode or retry tomorrow (UTC).")
            if reserve:
                db.execute(
                    "INSERT INTO usage VALUES (?, ?, 1) "
                    "ON CONFLICT(day, owner) DO UPDATE SET calls = calls + 1",
                    (day, user_id),
                )
    except sqlite3.Error as exc:
        raise LLMBudgetExceededError("Gemini usage tracking unavailable. Use demo mode.") from exc
