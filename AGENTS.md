# Atlas Crew AI: rules for coding agents

Read docs/ARCHITECTURE.md and docs/DECISIONS.md before changing anything.

## Must not be broken
- LLMs select by candidate ID only and never produce prices or totals.
- All money is integer minor units. No floats in cost paths. Use the
  existing services (money.py, budget_math.py).
- revision_count changes only in manager_revise and never exceeds 3.
- budget_check is the fan-in barrier and uses defer=True (ADR-009).
- Model IDs come from config (LLM_FAST_MODEL, LLM_MANAGER_MODEL). Never
  hardcode them.
- Tests never touch the network. Use FakeLLM or a mocked SDK.
- Never print, log, or commit GEMINI_API_KEY. .env stays gitignored.

## Working style
- Before writing code that uses an SDK or library (google-genai, LangGraph,
  Supabase, FastAPI, Next.js), check the current official docs or the
  installed package's real signatures. Do not write APIs from memory.
- Work in small steps. After each milestone, run pytest and ruff, then STOP
  and summarize: what you built, deviations, assumptions, and what to review.
- If something conflicts with an ADR, tell me before changing it. Record
  intentional changes as a new ADR in docs/DECISIONS.md.
- Run Python with backend\.venv\Scripts\python.exe.