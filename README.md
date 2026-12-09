# Atlas Crew AI

A multi-agent AI travel planner where specialized **Flight**, **Stay**, and **Activity** agents collaborate under a **Manager** supervisor using a **bounded cyclic budget-negotiation loop**, deterministic minor-unit cost math, and real-time SSE observability.

## Architecture Overview

- **Pre-LLM Feasibility Probe:** Checks cheapest possible flight + stay + daily floor before invoking any LLM.
- **Parallel Specialist Fan-Out & Targeted Re-Runs:** Specialists select only from grounded provider candidate IDs; when over budget, the Manager validates trade-off advice and re-runs only targeted agents (capped at 3 revisions).
- **Deterministic Money Math:** All prices and totals run in integer minor units (e.g., paise/cents)—never LLM arithmetic.
- **Post-Selection Sequencing:** Day-wise activities are ordered around the chosen stay's neighborhood and arrival/departure flight times.

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [docs/DECISIONS.md](docs/DECISIONS.md) for the full design.

## Project Layout

```text
AtlasCrew/
├── backend/       # FastAPI + LangGraph multi-agent engine & deterministic math
├── frontend/      # Next.js (App Router) UI (Milestone 5)
├── supabase/      # SQL migrations & RLS policies (Milestone 6)
└── docs/          # Architecture & ADRs
```

## Milestone 1 Quickstart (Backend Core & Tests)

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
pytest
```
