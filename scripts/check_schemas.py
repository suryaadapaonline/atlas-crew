#!/usr/bin/env python3
"""One live API call per M3 structured output schema. Not used by pytest."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_ROOT = REPO_ROOT / "backend"
sys.path.insert(0, str(BACKEND_ROOT))

from app.config import get_settings
from app.llm.client import (
    ActivitySelection,
    FlightSelection,
    StaySelection,
)
from app.schemas.plan import OptimizerAdvice
from google import genai
from google.genai import types


def main() -> int:
    parser = argparse.ArgumentParser(description="Check selected Gemini structured-output schemas.")
    parser.add_argument(
        "--only",
        choices=("flight", "stay", "activity", "optimizer"),
        help="Check only the named schema.",
    )
    args = parser.parse_args()
    settings = get_settings()
    key = settings.gemini_api_key.get_secret_value()
    if not key:
        print("FAIL: GEMINI_API_KEY is not set")
        print("Total LLM calls used: 0")
        return 1

    client = genai.Client(api_key=key)
    cases = [
        (
            "flight",
            FlightSelection,
            "Return ranked_ids containing FLT-1 and a short rationale.",
        ),
        (
            "stay",
            StaySelection,
            "Return ranked_ids containing STAY-1 and a short rationale.",
        ),
        (
            "activity",
            ActivitySelection,
            "Return day_plans for day_index 1 with candidate_ids [ACT-1] and a rationale.",
        ),
        (
            "optimizer",
            OptimizerAdvice,
            "Return overrun_minor 0 and recommended ceilings for flights 180000, stay 160000, activities 15000, and daily_living_floor_minor 45000.",
        ),
    ]
    if args.only:
        cases = [case for case in cases if case[0] == args.only]

    failed = False
    total_calls = 0
    for name, schema, instruction in cases:
        try:
            total_calls += 1
            response = client.models.generate_content(
                model=settings.llm_fast_model,
                contents=instruction,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=schema,
                    http_options=types.HttpOptions(
                        timeout=int(settings.llm_timeout_seconds * 1000)
                    ),
                ),
            )
            parsed = schema.model_validate_json(response.text)
            print(f"PASS {name}: {parsed.model_dump_json()}")
        except Exception as exc:  # noqa: BLE001 - schema checker must report any SDK/API failure
            failed = True
            print(f"FAIL {name}: {type(exc).__name__}: {exc}")

    print(f"Total LLM calls used: {total_calls}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
