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

The in-memory repository and API coordination reset when the process restarts. Supabase JWT verification and user-scoped persistence are implemented for M6; see [docs/supabase.md](docs/supabase.md).

## Milestone 5 frontend (Windows)

Run the backend and frontend in two PowerShell terminals from the repository root. For saved trips and auth, configure the project URL and anon key in each service. Use only public anon/publishable keys in the frontend; never use a service-role key.

**Terminal 1 — backend**

```powershell
cd backend
if (-not (Test-Path .venv)) { py -m venv .venv; .\.venv\Scripts\python.exe -m pip install -e ".[dev]" }
$env:REPOSITORY = "supabase"
$env:API_CORS_ORIGINS = '["http://localhost:3000"]'
$env:SUPABASE_URL = "https://<project-ref>.supabase.co"
$env:SUPABASE_ANON_KEY = "<anon-or-publishable-key>"
$env:LLM_MODE = "fake"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

**Terminal 2 — frontend**

```powershell
cd frontend
Copy-Item .env.local.example .env.local
# Edit .env.local with NEXT_PUBLIC_SUPABASE_URL and NEXT_PUBLIC_SUPABASE_ANON_KEY.
npm.cmd install
npm.cmd run dev
```

Apply the migration in `supabase/migrations/` first. In Supabase Authentication settings, allow `http://localhost:3000/login` and `http://localhost:3000/**` as redirect URLs and use `http://localhost:3000` as the local site URL. Create an account through `/signup` or **Authentication → Users**. The signup confirmation state follows the project's **Confirm email** setting.

Open `http://localhost:3000`. The planner requires login. To validate the frontend, run `npm.cmd run lint`, `npm.cmd run typecheck`, `npm.cmd run format:check`, `npm.cmd run test`, `npm.cmd run build`, and `npm.cmd run test:e2e` from `frontend`. Playwright saves 54 screenshots under `docs/screenshots/` for both themes at 360px, 768px, and 1280px, covering landing, planner, live, finished, login, signup, empty and populated dashboard, and the delete dialog. The visual run uses local mock Auth/JWKS and API fixtures on port 3010. The real saved-trip E2E test skips unless `E2E_REAL_AUTH=1`, `E2E_USER_EMAIL`, and `E2E_USER_PASSWORD` are set; configure the frontend Supabase URL/key and start the backend with `REPOSITORY=supabase`, `LLM_MODE=fake`, and CORS allowing `http://localhost:3010` before running it.

