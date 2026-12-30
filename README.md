# Atlas Crew AI

Atlas Crew AI turns a trip budget and travel preferences into a day-by-day itinerary with round-trip flights, a stay, and activities. A Manager coordinates specialist agents in LangGraph, while Python calculates costs in integer minor units and checks each round against the budget. The Next.js interface streams agent progress and shows what changed between budget revisions. The demo runs on mock data with FakeLLM.

## Screenshots

These Playwright screenshots show the interface with mock trip data.

![Trip in progress with agent statuses and a budget breakdown by revision](docs/screenshots/light-1280-live-trip.png)

![Finished itinerary with demo flights, a stay, activities, and a cost breakdown](docs/screenshots/light-1280-finished-plan.png)

[Planner in dark mode](docs/screenshots/dark-1280-planner.png) · [All screenshots](docs/screenshots/)

## Architecture

```mermaid
flowchart TD
    UI["Next.js web app"] -->|Submit or read trip| API["FastAPI"]
    API -->|SSE progress and replay| UI
    UI -->|Sign in| DB["Supabase Auth and Postgres with RLS"]
    API -->|User-scoped reads and writes| DB
    API --> P

    subgraph GRAPH["LangGraph planner"]
        P["Validate request and probe feasibility"] -->|Feasible| M["Manager · initial allocation"]
        P -->|Below essential floor| I["Infeasible result"]
        M --> F["Flight agent"]
        M --> S["Stay agent"]
        M --> A["Activity agent"]
        F --> C
        S --> C
        A --> C
        C["Deferred budget check · sequence activities and total costs"]
        C -->|Over budget with revisions left| B["Budget agent · trade-off advice"]
        B --> R["Manager · validate advice and revise ceilings"]
        R -.->|Targeted worker| F
        R -.->|Targeted worker| S
        R -.->|Targeted worker| A
        R -->|No revision instructions| Z
        C -->|Qualifying budget slack| E["One activity enrichment pass"]
        E --> C
        C -->|Ready to finish| Z["Manager · finalize plan"]
    end
```

The `budget_check` node uses `defer=True` to wait for the active workers in each round, including rounds that rerun only one specialist.

[Architecture and full state machine](docs/ARCHITECTURE.md) · [Decision records](docs/DECISIONS.md) · [Interview notes](docs/INTERVIEW_NOTES.md)

## Features

- Enter dates, traveler count, a budget, pace, and interests for a round trip to one destination.
- Check the minimum cost of flights, a stay, and the daily living reserve before invoking the LLM.
- Select flights, stays, and activities from provider candidate IDs. Resolve prices from those records and charge only for activities that fit the final schedule.
- Rerun only the affected specialists when a budget revision is needed. Demo mode allows up to three revisions and surfaces infeasible, over-budget, and degraded outcomes.
- Follow agent events and per-revision budget breakdowns over replayable server-sent events (SSE), then open a day-by-day itinerary with local times.
- Sign in as a guest or with an account, and reopen or delete trips from an owner-scoped dashboard.

## Tech stack

| Layer | Technology |
| --- | --- |
| Web | Next.js App Router, React, TypeScript, Tailwind CSS |
| API and planning | Python, FastAPI, Pydantic, LangGraph, Uvicorn, SSE |
| Auth and storage | Supabase Auth, PostgreSQL, row-level security (RLS) |
| Demo and evaluation | Mock travel providers, FakeLLM, independent exhaustive oracle |
| Tests and lint | pytest, Ruff, Vitest, Playwright, ESLint |

## Run locally

The PowerShell examples use Python 3.12 and Node.js 22, the versions configured in CI. Start in the repository root.

```powershell
py -3.12 -m venv backend\.venv
backend\.venv\Scripts\python.exe -m pip install -e ".\backend[dev]"
```

### Try the planner from the terminal

The CLI runs on mock data with FakeLLM and needs no Supabase project or model credentials. The fixed clock makes the example repeatable. The CLI budget is in major units, so `90000` means ₹90,000.

```powershell
$env:PROVIDER_MODE = 'mock'
$env:MAX_REVISIONS = '3'
Push-Location backend
.\.venv\Scripts\python.exe -X utf8 -m app.cli run --llm fake --today 2027-01-01 `
  --origin Bengaluru --destination Goa --start 2027-06-10 --end 2027-06-14 `
  --budget 90000 --currency INR --interests beaches,food
Pop-Location
```

### Run the web app

1. Apply all SQL files in [supabase/migrations](supabase/migrations/) to a Supabase project in filename order. Enable Anonymous Sign-Ins to use the guest demo. Set the Supabase Auth Site URL to `http://localhost:3000` and allow that origin's `/login` redirect.
2. Use [.env.example](.env.example) to create the private root `.env`. If you already use `backend/.env`, edit that file because the backend reads it first. Set `SUPABASE_URL` and `SUPABASE_ANON_KEY` from your project. Set `REPOSITORY=supabase`, `PROVIDER_MODE=mock`, `LLM_MODE=fake`, `MAX_REVISIONS=3`, and `API_CORS_ORIGINS=["http://localhost:3000"]`. The example uses JWKS for JWT verification. See the repo's [Supabase setup notes](docs/supabase.md) if your project uses legacy signing.
3. Use [frontend/.env.local.example](frontend/.env.local.example) to create `frontend/.env.local`. Set `NEXT_PUBLIC_SUPABASE_URL` and `NEXT_PUBLIC_SUPABASE_ANON_KEY` to the same project URL and publishable or legacy anon key. Keep `NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8000` and `NEXT_PUBLIC_ENABLE_GEMINI=false` for the demo.
4. Start FastAPI from the repository root in the first terminal.

   ```powershell
   backend\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000 --workers 1
   ```

5. Start Next.js in a second terminal from the repository root, then open `http://localhost:3000`.

   ```powershell
   cd frontend
   npm.cmd ci
   npm.cmd run dev
   ```

## Demo mode

Choose **Try the demo** on the landing or login page to start a Supabase guest session. Try Bengaluru to Goa with four nights, one traveler, a ₹90,000 budget, and interests in beaches and food. Choose future dates in the browser. The graph runs on mock data with FakeLLM, and the itinerary marks its sample prices and places as **Demo**.

A guest can save up to five trips. Deleting a trip frees a slot. Signing out or losing the browser session can make those trips inaccessible. [Demo setup and guest retention](docs/DEMO_MODE.md)

## Run tests and evals

Run backend checks from the repository root. The pytest marker keeps the credential-gated test out of this offline run.

```powershell
Push-Location backend
.\.venv\Scripts\python.exe -m pytest -m "not live"
.\.venv\Scripts\python.exe -m ruff check . ../evals ../scripts
Pop-Location
```

Run frontend checks after installing dependencies.

```powershell
Push-Location frontend
npm.cmd run lint
npm.cmd run typecheck
npm.cmd run test
Pop-Location
```

Run the full evaluation from the repository root. It runs offline on mock data with FakeLLM, writes result JSON and separate timing data under `evals/results/`, and refreshes the generated report and chart.

```powershell
backend\.venv\Scripts\python.exe -m evals.run --scenarios 300 --seed 1
```

## Eval results

All results below are **on mock data / FakeLLM**. The workload uses 300 seeded INR scenarios with the clock fixed to January 1, 2027. The oracle independently checks essential affordability and searches for a schedule that can meet the daily activity targets.

| Metric on mock data / FakeLLM | Result | What was counted |
| --- | --- | --- |
| Full-day activity minimum, oracle-classified | **98.66% (147/149)** | The denominator includes only trips where the oracle found an in-budget assignment that meets the applicable daily targets. The planner passed if it scheduled at least two activities on every full day. |
| Raw invariant pass | **60.70% (156/257)** | Counts all essentially feasible trips. A missed full-day minimum counts as a violation even when the mock catalog, timing, pace, or budget makes it unavoidable. It was the only violation type recorded. |
| Budget adherence | **100% (257/257)** | All essentially feasible cases reported a trip total at or below budget. |
| Essential feasibility probe agreement with the oracle | **100% (300/300)** | The graph completed 257 cases and marked 43 infeasible. |
| Recovery from a transient timeout or rate limit | **100% (75/75 per fault)** | Every injected timeout and rate-limit case completed after the targeted worker retry. |
| Recovery from a transient empty provider result | **0% (0/75)** | All 75 cases returned a degraded plan. The worker retry policy treats empty results as non-retryable. |
| Determinism | **Byte-identical canonical scenario results** | Running the same seed twice produced the same canonical rows, with runtime, event timestamps, and narrative excluded. |

[Full evaluation methodology and results](docs/EVALS.md)

## Known limitations

- Trip results use mock data. Prices outside curated cities are illustrative. Mock activity and stay locations use curated area coordinates.
- The sequencer omits venue opening hours, sunset times, routing, and travel time between activities.
- The final activity pass can spend leftover budget on extras. It selects without knowing how many schedule slots remain and does not upgrade the flight or stay.
- A transient empty provider result recovered in **0% (0/75)** of fault-injection cases on mock data / FakeLLM. All 75 cases degraded.
- Replay buffers, trip rate limits, and concurrency limits are scoped to one backend process. Run one backend instance with one worker. Supabase stores saved trips and idempotency keys when enabled. Optional model day limits survive restarts when the usage database stays on the same persistent volume.
- Guest trip caps limit storage per account. Orphaned guest accounts and their saved trips require periodic cleanup.

[Known limitations in the project docs](docs/KNOWN_LIMITATIONS.md)
