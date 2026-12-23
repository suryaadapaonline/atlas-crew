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
    BC[budget_check defer=True<br/>deterministic totals & fan-in]
    BC -- errors / degraded --> MF[manager_finalize]
    BC -- completed & slack above threshold --> US[use_remaining_slack<br/>one ID-only activity pass]
    US --> BC
    BC -- completed & no qualifying slack --> MF
    BC -- over budget AND revision_count < 3 --> BO[budget_optimizer<br/>LLM trade-off advice]
    BC -- over budget AND revision_count >= 3 --> MF
    BO --> MR[manager_revise<br/>validates advice, sets new ceilings,<br/>revision_count += 1]
    MR -. Send only targeted agents .-> F
    MR -. .-> A
    MR -. .-> AC
    MR -. no slack left .-> MF
    MF --> E([END])
    FI --> E
```

> Live exported diagram from compiled LangGraph: [docs/diagrams/trip_graph.mmd](diagrams/trip_graph.mmd)

### Milestone 3 Implementation Notes
- Gemini is injected through `LLMClient` via `GeminiClient`; fake and live implementations share the same graph contracts.
- Calls use Pydantic response schemas, one schema/JSON repair retry, bounded backoff for transient 429/5xx/timeout failures, and per-run call/token guardrails.
- Candidate data is fenced from instructions in prompt templates; flight/stay selections remain candidate-ID-only, while activity and narrative output receive code-side validation.
- Narrative amounts are guarded against `BudgetReport` and replaced with a code-generated template on mismatch.
- Retryable worker failures receive at most one targeted worker `Send` retry; the final status is degraded after retry exhaustion.
- The activity selector targets at least one item on flight-constrained first/last days and two on full days when candidate timing and the activity ceiling allow. An unmet target is retained as a visible plan warning and event. The feasibility probe uses the same target count and the cheapest candidates, while keeping activity cost a soft quality target rather than rejecting an otherwise viable trip.
- `ActivityResult` preserves selected candidate IDs until the deferred `budget_check` barrier can sequence them with the selected flight and stay. Budget totals use only final scheduled `ActivityItem` costs; items removed by timing or pace constraints are removed from selection state and reported as debug progress. `manager_finalize` uses this reconciled itinerary directly.
- Once a completed plan has slack above `ACTIVITY_SLACK_THRESHOLD_MINOR` (default 5000 minor units), the graph runs one bounded ID-only activity enrichment node. It rechecks the full trip total with deterministic budget math, preserves the previous selection on overrun, and returns through the deferred budget barrier. It is not a revision and never changes `revision_count`; degraded and over-budget plans skip it.
- Mock activity records carry explicit areas; curated city catalogs cover each requested interest category with multiple candidates and free options. The activity worker emits a warning event when no selected category matches a requested interest.
- CLI runs display configured model IDs and total LLM calls.

### Milestone 4 Implementation Notes
- FastAPI exposes typed health, trip creation, trip status, and SSE endpoints. Trip creation returns immediately and a background task continues the graph independently of stream clients.
- The run task consumes LangGraph `astream(stream_mode="updates")`. Synchronous graph nodes, including Gemini calls, execute on LangGraph's worker thread pool so they do not block the ASGI event loop. The installed LangGraph 1.3.0 `CompiledStateGraph.astream` signature and official streaming reference were checked for this implementation.
- `RunEventBus` assigns each API event a monotonic `seq` when published, buffers events per trip, supports replay after `Last-Event-ID`, emits heartbeat comments, and retains events through a terminal `done` or sanitized `error` event. Buffers, tasks, idempotency keys, rate counters, and run limits are process-local in M4.
- Flight and activity clocks are local wall times: flight timestamps are naive datetimes paired with IANA timezone fields, and each `DayPlan` declares its timezone for local activity clock values. Mock venues and stays use explicit area coordinates.
- Finished run records and event buffers expire after `API_RUN_TTL_SECONDS` (default 3600) and storage is bounded by `API_MAX_STORED_RUNS`. Idempotency keys are scoped per user and expire with the run TTL. `API_TRUSTED_PROXY_COUNT` controls how many forwarded proxy hops the injectable rate-limit key resolver trusts.
- The `TripRepository` protocol currently uses a thread-safe in-memory implementation. `get_current_user` returns a fixed development identity until M6 Supabase JWT verification. Ownership checks return 404 for trips belonging to another user.
- API limits are configured with `API_RATE_LIMIT_PER_MINUTE`, `API_RATE_LIMIT_WINDOW_SECONDS`, and `API_MAX_CONCURRENT_RUNS`; SSE heartbeat interval uses `API_SSE_HEARTBEAT_SECONDS`; CORS origins use JSON-list `API_CORS_ORIGINS`.
- Known product limitations are tracked in [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).

### Milestone 2 Implementation Notes
- **Fan-in barrier (`defer=True`)**: `budget_check` uses LangGraph 1.3 `defer=True` rather than a static multi-source list edge so it executes once per round both after the 3-way `manager_plan` fan-out and after 1- or 2-worker targeted `Send` re-runs from `manager_revise`.
- **Degraded short-circuit**: If any worker records a `NodeError` (provider error or rejected `hallucinated_id`), `budget_check` routes directly to `manager_finalize` so partial healthy state is preserved and `FinalPlan.status` is marked `degraded`.
- **Empty-instruction fallback**: If `manager_revise` finds zero categories with remaining slack above their floors, `route_revisions` exits cleanly to `manager_finalize`.

## 3. Milestone Roadmap

| Milestone | Scope |
|---|---|
| **M1** | Monorepo skeleton, config, Pydantic schemas, `money.py`, `budget_math.py`, `itinerary_sequencer.py`, provider interfaces + price-elastic mock providers, unit tests |
| **M2** | LangGraph state machine with fake LLM + mock providers: fan-out, fan-in, bounded revision loop, feasibility exit, CLI runner |
| **M3** | Gemini structured-output LLM client with schema repair retry and selection-by-ID prompts |
| **M4** | FastAPI routes + replayable SSE, in-memory trip repository, development-user dependency, rate/concurrency limits |
| **M5** | Next.js App Router UI: planner form, live agent timeline, budget meter, day-wise itinerary |
| **M6** | Supabase Auth, SQL migrations, RLS policies, persistence |
| **M7** | Live travel provider adapters + `live -> cache -> mock` fallback chain |
| **M8** | Budget-adherence evaluation suite, deployment setup, portfolio documentation |
