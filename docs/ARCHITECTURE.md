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
- Flight and activity clocks are local wall times: flight timestamps, including return arrival, are naive datetimes paired with IANA timezone fields, and each `DayPlan` declares its timezone for local activity clock values. For an unmapped mock destination, flight and day clocks use the origin's mapped timezone. Mock venues and stays use explicit area coordinates.
- Finished run records and event buffers expire after `API_RUN_TTL_SECONDS` (default 3600) and storage is bounded by `API_MAX_STORED_RUNS`. Idempotency keys are scoped per user and expire with the run TTL. `API_TRUSTED_PROXY_COUNT` controls how many forwarded proxy hops the injectable rate-limit key resolver trusts.
- The `TripRepository` protocol has an in-memory implementation for tests and a Supabase REST implementation selected by `REPOSITORY=supabase`. Supabase calls carry the anon key plus the verified caller JWT, so database RLS applies to all reads and writes.
- API limits are configured with `API_RATE_LIMIT_PER_MINUTE`, `API_RATE_LIMIT_WINDOW_SECONDS`, and `API_MAX_CONCURRENT_RUNS`; SSE heartbeat interval uses `API_SSE_HEARTBEAT_SECONDS`; CORS origins use JSON-list `API_CORS_ORIGINS`.
- Known product limitations are tracked in [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).

### Milestone 5 Round 1 Frontend Foundations
- `/frontend` is a Next.js App Router, strict TypeScript, Tailwind CSS 4 project with Lucide, ESLint, Prettier, and Vitest. `src/styles/tokens.css` holds shared light/dark tokens; the Tailwind `@theme inline` mapping is in the imported app stylesheet so Tailwind utilities use the theme variables.
- Atlas Journal typography and palette are shared across the future journal plan and console-shaped live view. Theme defaults to `prefers-color-scheme`; an early inline bootstrap applies saved user preference before paint. Agent identity uses icon, label, and text status; budget category keys include labels and patterns.
- `npm run api:types` generates TypeScript types from FastAPI OpenAPI. SSE payload type `AgentEvent` is exposed through the stream response's `x-sse-event-schema` reference. The frontend client uses fetch streaming, replay IDs, bounded reconnect backoff, and abort signals.
- `reduceEvents` deduplicates by `seq`, sorts replayed/out-of-order events, and derives agent state, revision, budget history, warnings, and terminal status. Vitest covers reducer behavior, SSE parsing, money formatting, and AA/3:1 contrast thresholds; `npm run build` runs tests and typecheck first.

### Milestone 5 Round 2 Pages
- The landing page links into `/trips/new`; the planner validates route, dates, traveler bounds, notes, and currency-specific budget input before sending the generated `TripRequest` shape. Budget text is parsed as decimal text with integer arithmetic; trip totals shown later always come from backend reports/events.
- `/trips/[id]` fetches status and final plan first, then connects to replayable SSE for active runs. The timeline uses the existing reducer and only renders user-facing events. It transitions from the Voyage Console live layout to an Atlas Journal itinerary for completed and degraded plans, and has explicit infeasible, over-budget, failed, unavailable, rate-limited, reconnecting, and offline messages.
- Budget-check events include the allocation in force alongside the actual category amounts and currency. This lets the live budget panel compare allocation and actual for each backend revision without deriving or estimating prices in the browser.
- Scheduled activity items preserve their provider `source` so the journal can display the shared Demo data badge on mock-sourced activities, just as it does for mock flight and stay cards.
- Frontend tests cover decimal-string minor-unit parsing, form validation, server-rendered terminal views, and Playwright responsive screenshots. M6 Round 2 adds mocked auth/dashboard component tests and local-auth visual E2E coverage.

### Milestone 6 Round 2 Frontend Auth and Saved Trips
- Browser and server Supabase clients use `@supabase/ssr` and only `NEXT_PUBLIC_SUPABASE_URL` plus `NEXT_PUBLIC_SUPABASE_ANON_KEY`. The Next.js 16 `src/proxy.ts` refreshes cookies and gates `/trips`; the protected server layout checks claims again. Login `next` targets are normalized to same-origin relative paths.
- Missing or invalid public Supabase settings produce an explicit configuration state on the auth pages and prevent an auth request. Auth failures are mapped by provider code/status; sanitized underlying details are logged only in development. Planning fetch failures identify the configured API origin and the expected frontend CORS origin.
- Auth uses Supabase SSR cookie storage. The API client obtains the current access token from the Supabase session, sends it as a bearer header, refreshes and retries once after 401, then signs out and routes to login if the retry also returns 401. The fetch-based SSE client uses the same path and never retries a final 401 or a 403.
- `/trips` reads owner-scoped list results from FastAPI, displays backend budget/total minor units with the response currency, and supports pagination and confirmed deletion. The list response includes currency so the client can format amounts without guessing.
- Saved-trip links use canonical 32-character hexadecimal IDs. A restarted backend serves completed plans and events from persistence and marks orphaned active runs as interrupted.
- The Playwright visual suite runs against an in-process test Auth/JWKS fixture and mocked planning API. It saves login, signup, empty/populated dashboard, delete-dialog, planner, live, and finished-plan screenshots at 360px, 768px, and 1280px in both themes. A separate real Supabase + backend flow skips unless `E2E_USER_EMAIL` and `E2E_USER_PASSWORD` are configured.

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

## 7. Supabase schema and RLS

### Offline evaluation (M8 Round 1)

`evals.scenarios` generates seeded requests using an independent exhaustive candidate oracle. `evals.oracle` independently enumerates flight/stay pairs, activity subsets, daily assignments and permutations; essential feasibility and daily quality targets are measured separately. `python -m evals.run` invokes the compiled graph with mock providers, FakeLLM and a fixed date, records canonical scenario results and separate timing observations, reruns for determinism, and checks transient/persistent worker faults and adversarial descriptions. Scripted revision-depth coverage is separate from natural workload statistics. `docs/EVALS.md` and its SVG chart are generated from those results. CI compares a reduced run with its measured full-run prefix. The optional Gemini sample is explicitly invoked and capped; it is never part of CI. M7 live providers are intentionally deferred.

The versioned migration in `supabase/migrations/` creates `public.trips`, `public.itinerary_items`, and `public.agent_logs`. Every table has a `user_id` reference to `auth.users` with cascading deletion. The trip UUID is the canonical persistent identifier; the API renders it as the existing 32-character hex string.

- `trips` stores the validated request, run status, final plan JSON, total minor-unit cost, revision count, timestamps, and optional idempotency key. A partial unique index scopes non-null idempotency keys by user.
- `itinerary_items` stores flight, stay, and scheduled activity rows. `local_date`, `start_time`, and `end_time` are local wall-clock values; `details` carries the relevant IANA timezone.
- `agent_logs` stores every emitted event under its monotonic SSE `seq`; the full public event is retained in `payload` for replay.
- All tables enable RLS. Policies are limited to `authenticated` and compare `(select auth.uid())` with `user_id`. Items and logs also check that the referenced trip belongs to the same user. Trips and items allow owner CRUD; logs allow owner SELECT and INSERT only. `anon` receives no table grants or policies.

`get_current_user` verifies the bearer JWT's signature, expiry, audience, issuer, and subject. `SUPABASE_JWT_MODE=jwks` uses the Supabase Auth JWKS endpoint with an in-process cache and one refresh after an unknown `kid`; `SUPABASE_JWT_MODE=hs256` is available for legacy projects only when `SUPABASE_JWT_SECRET` is configured. Never send the service-role credential. The REST adapter sends `SUPABASE_ANON_KEY` as `apikey` and the caller token as `Authorization: Bearer ...`.

The run task keeps the caller's access token only while it executes. Event rows are batched off the event loop; the SSE buffer remains the live source. A finished trip can replay its persisted event payloads after process restart. Plan, itinerary-item, status, and event-log writes are isolated; any persistence failure leaves the generated plan available in the live process and adds a user-facing warning. The backend logs the failed stage and sanitized PostgREST status/code/message/details/hint. Only development error events expose allowlisted stage and error codes. Database state cannot be recovered after restart unless the write succeeded. See ADR-023.
