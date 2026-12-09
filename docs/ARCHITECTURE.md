# Atlas Crew AI — Architecture (Phase 0 Locked)

> Multi-agent AI travel planner powered by a cyclic supervisor-worker state machine (LangGraph), deterministic minor-unit budget math, tool-grounded candidate selection, FastAPI + SSE streaming, Next.js, and Supabase.

## 0. Core Design Principles

1. **LLMs reason, code calculates.** All money math uses deterministic Python integer minor units (e.g., paise or cents). The LLM never computes or invents a price.
2. **LLMs select, tools supply facts.** Specialist workers receive normalized candidates from provider adapters and select/rank by candidate ID only.
3. **Bounded loops.** The budget revision loop has a hard cap (`max_revisions = 3`) enforced in code and always terminates with an explicit status (`completed`, `over_budget`, `infeasible`, or `degraded`).
4. **Everything behind interfaces.** Providers (`FlightProvider`, `StayProvider`, `PlacesProvider`) and the `LLMClient` sit behind typed Python protocols so deterministic mocks, fake LLMs, Gemini, and live travel APIs run the exact same graph.
5. **Observable by default.** Every graph node emits typed `AgentEvent` records that drive both the live SSE stream and persistent `agent_logs`.

## 1. System Architecture

```text
┌────────────────────┐   HTTPS + SSE    ┌──────────────────────────────┐
│ Next.js (App Router)│ ───────────────▶│ FastAPI                      │
│ Tailwind, TS        │ ◀─── events ─── │  /api/trips (POST → run_id)  │
│ Supabase JS (auth)  │                 │  /api/trips/{id}/stream (SSE)│
└─────────┬───────────┘                 │  JWT verification dependency │
          │ login / session             │  LangGraph runtime           │
          ▼                             └───────┬───────────┬──────────┘
┌────────────────────┐                          │           │
│ Supabase           │◀── user-scoped client ───┘           │
│ Auth + Postgres+RLS│                                      ▼
└────────────────────┘                    ┌───────────────────────────────┐
                                          │ Provider layer (protocols)    │
                                          │ Flights · Stays · Places      │
                                          │ Live adapters | Mock adapters │
                                          └───────────────────────────────┘
                                          ┌───────────────────────────────┐
                                          │ LLM client (Gemini, behind    │
                                          │ interface; fake for tests)    │
                                          └───────────────────────────────┘
```

## 2. LangGraph State Machine

```mermaid
flowchart TD
    S([START]) --> V[validate_input]
    V --> P[feasibility_probe<br/>cheapest flight + stay + floor]
    P -- infeasible --> FI[finalize_infeasible]
    P -- feasible --> MP[manager_plan<br/>initial allocation 40/35/25]
    MP --> F[flight_agent]
    MP --> A[accommodation_agent]
    MP --> AC[activity_agent]
    F --> BC
    A --> BC
    AC --> BC
    BC[budget_check<br/>deterministic totals<br/>fan-in barrier]
    BC -- total <= budget --> MF[manager_finalize]
    BC -- over budget AND revision_count < 3 --> BO[budget_optimizer<br/>LLM trade-off advice]
    BC -- over budget AND revision_count >= 3 --> MF
    BO --> MR[manager_revise<br/>validates advice, sets new ceilings,<br/>revision_count += 1]
    MR -. Send only targeted agents .-> F
    MR -. .-> A
    MR -. .-> AC
    MF --> E([END])
    FI --> E
```

## 3. Milestone Roadmap

| Milestone | Scope |
|---|---|
| **M1** | Monorepo skeleton, config, Pydantic schemas, `money.py`, `budget_math.py`, `itinerary_sequencer.py`, provider interfaces + price-elastic mock providers, unit tests |
| **M2** | LangGraph state machine with fake LLM + mock providers: fan-out, fan-in, bounded revision loop, feasibility exit, CLI runner |
| **M3** | Gemini structured-output LLM client with schema repair retry and selection-by-ID prompts |
| **M4** | FastAPI routes + SSE streaming |
| **M5** | Next.js App Router UI: planner form, live agent timeline, budget meter, day-wise itinerary |
| **M6** | Supabase Auth, SQL migrations, RLS policies, persistence |
| **M7** | Live travel provider adapters + `live -> cache -> mock` fallback chain |
| **M8** | Budget-adherence evaluation suite, deployment setup, portfolio documentation |
