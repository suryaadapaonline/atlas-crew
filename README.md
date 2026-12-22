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

## Milestone 4 API and SSE

Start the API from the backend folder. The default `LLM_MODE=fake` works without network access; set `LLM_MODE=gemini` and configure the Gemini environment values in `.env` to use Gemini.

```powershell
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

Create a trip and keep its ID in PowerShell:

```powershell
$body = '{"origin":"Bengaluru","destination":"Goa","start_date":"2030-01-10","end_date":"2030-01-14","travelers":1,"budget_minor":2900000,"currency":"INR","preferences":{"pace":"relaxed","interests":["beaches","food"]}}'
$created = curl.exe -sS -X POST http://127.0.0.1:8000/api/trips -H "Content-Type: application/json" -H "Idempotency-Key: demo-trip-001" -d $body | ConvertFrom-Json
$tripId = $created.trip_id
```

Stream the run with `curl.exe -N` so event chunks display as they arrive. Reconnect with `Last-Event-ID` to replay only newer buffered events:

```powershell
curl.exe -N "http://127.0.0.1:8000/api/trips/$tripId/stream"
curl.exe -N -H "Last-Event-ID: 4" "http://127.0.0.1:8000/api/trips/$tripId/stream"
curl.exe -sS "http://127.0.0.1:8000/api/trips/$tripId"
```

The M4 repository, event buffer, idempotency, rate limiting, and development user are in memory and reset when the process restarts. Supabase JWT verification and persistence are planned for M6.

