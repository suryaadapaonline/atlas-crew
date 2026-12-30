# Architecture Decision Records (Phase 0)

All Section 10 decisions are locked below for v1 so Milestone 1 onward has zero ambiguity.

## ADR-001: Activity vs. Stay Execution Order
- **Decision:** Run `flight_agent`, `accommodation_agent`, and `activity_agent` in **parallel**, then execute a deterministic **re-sequencing pass** in `manager_finalize` (`itinerary_sequencer.py`) to order daily activities by proximity to the selected stay and clip Day 1 / Day N windows to flight arrival/departure times.
- **Rationale:** Preserves true parallel multi-agent fan-out latency while still avoiding impossible airport-to-hotel/activity timing.

## ADR-002: LLM Model Tiering
- **Decision:** All agents use `gemini-3.8-flash` by default. `LLM_FAST_MODEL` and `LLM_MANAGER_MODEL` remain separate configurable values, but both currently default to `gemini-3.8-flash` so one model serves every agent unless either setting is overridden. No model ID is hardcoded in agent code.
- **Rationale:** Provides consistent real-model behavior now and keeps future fast/manager tiering possible without changing agent or graph code.

## ADR-003: Currency & Money Representation
- **Decision:** Single base currency per trip, defaulting to `INR` (also supporting `USD`, `EUR`, `GBP`, `JPY`). All monetary amounts are stored and calculated strictly as integer minor units (e.g., paise or cents; 0-decimal currencies like `JPY` use `minor_factor = 1`).
- **Rationale:** Eliminates floating-point rounding drift and guarantees reproducible budget audits.

## ADR-004: v1 Trip Scope
- **Decision:** Round-trip flights, one destination city, one continuous stay per trip. Multi-city and multi-stay itineraries are deferred to v2.
- **Rationale:** Keeps candidate schemas, feasibility probing, and day-wise sequencing crisp and thoroughly testable.

## ADR-005: Travel Data Provider Rollout
- **Decision:** Ship Milestone 1–6 with deterministic, seeded, price-elastic mock providers (`FlightProvider`, `StayProvider`, `PlacesProvider`) behind stable protocols; add live adapters (Duffel/Amadeus/Places) with `live -> cache -> mock` fallback in Milestone 7.
- **Rationale:** Guarantees deterministic testing of the budget negotiation loop without external API flakiness.

## ADR-006: Supabase Data Access Pattern
- **Decision:** FastAPI verifies the user's JWT and queries Supabase using a **user-scoped client** so Postgres Row-Level Security (`user_id = auth.uid()`) enforces isolation on `trips`, `itinerary_items`, and `agent_logs`.
- **Rationale:** Defense-in-depth without relying on service-role bypasses on request paths.

## ADR-007: Deployment Target
- **Decision:** Next.js frontend on Vercel; FastAPI + LangGraph SSE backend on Cloud Run or Render (platforms supporting long-lived SSE streams).

## ADR-008: Idempotency & Rate Limiting
- **Decision:** Include `idempotency_key` in the `TripRequest` / `trips` schema from Day 1; implement request-level rate limiting alongside M4/M6 API wiring.

## ADR-009: Deferred Fan-In Barrier for Targeted `Send` Re-runs
- **Decision:** Register `budget_check` with `defer=True` in LangGraph 1.3 (`add_node("budget_check", budget_check, defer=True)`) and individual edges from each worker, instead of a static list-barrier edge (`add_edge([flight, stay, activity], "budget_check")`).
- **Rationale:** A static list-barrier requires all three workers to run before firing and stalls when `manager_revise` dispatches only 1 or 2 workers via `Send`. `defer=True` fires `budget_check` exactly once after all active tasks in the round complete—whether 3 workers or 1.

## ADR-010: Strict Candidate-ID Rejection & Degraded Partial State
- **Decision:** Any worker selection ID missing from the provider's candidate set is rejected (`NodeError(code="hallucinated_id")`, `status="error"`). When `errors` or worker failures exist, `budget_check` routes straight to `manager_finalize`, preserving healthy worker results and finalizing with `status="degraded"`.
- **Rationale:** Prevents hallucinated IDs from entering `FinalPlan` and avoids running `budget_optimizer` over incomplete category totals.
- **Superseded for retryable worker failures:** A retryable LLM/provider failure may be retried once via ADR-013; strict unknown-candidate-ID failures remain degraded immediately.

## ADR-011: Round-0 Quality Preference with Revision Relaxation
- **Decision:** On Round 0, `flight_agent` prefers nonstop flights (`allow_layovers=False`) and `accommodation_agent` prefers central/mid areas (`widen_area=False`), falling back on empty results. When targeted by a `RevisionInstruction`, they relax to layover flights and outer-neighborhood stays.
- **Rationale:** Matches real traveler trade-offs and demonstrates authentic multi-round budget negotiation between feasibility floors and initial selections.

## ADR-013: One-Time Retryable Worker Retry
- **Decision:** Supersedes the direct-finalize behavior of ADR-010 only for retryable worker failures. A worker may receive one targeted `Send` retry; retry counts are capped at one per category, and a success is recorded so stale initial errors do not degrade the plan. Retry exhaustion or a second failure finalizes with `status="degraded"`. Hallucinated IDs, validation failures, and non-retryable failures do not trigger this worker retry.
- **Rationale:** Recovers transient LLM/provider outages without weakening candidate-ID rejection or allowing unbounded graph loops.

## ADR-012: Injectable Date Clock for Deterministic Validation
- **Decision:** `TripRequest` reads an optional `"today"` date from Pydantic `ValidationInfo.context`, and `build_trip_graph` / `validate_input` accept `clock: Callable[[], date] = date.today`.
- **Rationale:** Ensures date validation tests and reproducible CLI runs remain stable regardless of wall-clock date.

## ADR-014: Daily Quota Errors Do Not Trigger Worker Retries
- **Decision:** Gemini daily-quota HTTP 429 errors become typed rate-limit errors with `retryable=False` and a clear message naming the exhausted model. Per-minute 429 errors retain bounded client backoff and may be retried once at the graph worker boundary.
- **Rationale:** Daily quotas cannot recover within a graph run, so retrying wastes calls and delays degraded finalization. The smoke and schema-check scripts support selecting a single scenario or schema and report total LLM calls to make live quota use visible.

## ADR-015: Shared Gemini Retry Path and Configurable Timeout
- **Decision:** Live smoke and schema-check scripts use `GeminiClient`. All API attempts, including schema repair requests and their retries, use the same bounded exponential backoff with jitter and count against per-run call caps. Server errors and httpx/SDK timeout exception types are retried; daily-quota 429 errors remain non-retryable. The per-call timeout is configured by `LLM_TIMEOUT_SECONDS` and defaults to 60 seconds.
- **Rationale:** Keeping live scripts on the application's client path makes retry behavior, call accounting, and timeout handling consistent and predictable when rationing API quota.

## ADR-016: Best-Effort Daily Activity Minimums and Bounded Slack Enrichment
- **Decision:** Itineraries target at least two activities on full days and one on first/last days when flight windows, candidate availability, pace caps, and the allocated activity budget allow. The feasibility probe uses the same daily floor, but activity spend remains a soft quality target: unmet minimums produce a visible warning and warning event rather than failing an otherwise feasible trip. A completed in-budget plan may run one `use_remaining_slack` node when remaining slack exceeds `ACTIVITY_SLACK_THRESHOLD_MINOR` (default 5000 minor units). That node selects only provider candidate IDs, verifies the resulting trip total through budget math, rolls back the activity selection if it would exceed budget, counts its LLM call, emits events, and does not increment `revision_count`. Degraded and over-budget plans skip the node. Mock catalogs use explicit activity areas and provide at least two candidates per interest category, including multiple free choices for each curated city and the generic fallback.
- **Rationale:** Daily variety should be guaranteed where feasible without turning optional activities into a hard trip-feasibility condition. A single audited enrichment pass can use spare budget without weakening the revision bound or budget invariant.

## ADR-017: Budget Only Activities That Survive Final Sequencing
- **Decision:** `ActivityResult` preserves selected candidate IDs through the worker phase. At the deferred `budget_check` barrier, selected activities are sequenced with the actual flight and stay, dropped IDs are removed from the result, and activity cost is recalculated from final `ActivityItem` costs before computing the trip total. Dropped activities emit debug progress, not a user warning. The slack pass applies the same rule and verifies its budget against scheduled survivors. `manager_finalize` returns the reconciled itinerary without sequencing it a second time. Clarified by ADR-019.
- **Rationale:** The displayed itinerary and charged activity total must describe the same scheduled items, and timing or pace clipping must not leave unshown costs in the budget report.

## ADR-018: Async API Runs with Process-Local Replay
- **Decision:** FastAPI starts one background coroutine per trip and consumes the compiled graph through `astream(stream_mode="updates")`. Graph nodes and LLM clients remain synchronous; LangGraph executes sync node work on its worker thread pool so the ASGI event loop remains available for SSE clients and other requests. A process-local event bus assigns monotonic sequence numbers at publish time and buffers each run for `Last-Event-ID` replay. Trip records, authentication identity, idempotency, event buffers, rate limits, and concurrent-run limits are process-local behind replaceable repository/dependency boundaries for M6.
- **Rationale:** This preserves the existing synchronous LLM and graph contracts, keeps streaming responsive without converting every graph node to async, and provides replay and ownership semantics while the service is single-process and persistence/auth are deferred.

## ADR-019: Explicit Local Times, Curated Coordinates, and Bounded API State
- **Decision:** Flight wall-clock fields remain naive local datetimes and carry explicit IANA departure and destination timezone names; activity clock times are local to `DayPlan.timezone`. Mock activity and stay coordinates are selected from explicit area coordinates. Internal sequencing drops are `agent_progress` debug events; only user-visible warning events are copied into `FinalPlan.warnings`. After an accepted remaining-slack pass, category ceilings are tightened to realized category spend. API run records and event buffers expire after `API_RUN_TTL_SECONDS` (default 3600) and are capped by `API_MAX_STORED_RUNS`; idempotency keys are scoped by user and expire with the same TTL. Rate limits use a pluggable resolver that ignores forwarded headers unless `API_TRUSTED_PROXY_COUNT` is configured, then trusts only that number of rightmost proxy hops.
- **Rationale:** Local wall times must not claim to be UTC, displayed places and allocations must be internally consistent, and process-local API state needs explicit bounds while the service remains single-worker before M6.

## ADR-020: Atlas Journal Identity with Voyage Console Live Structure
- **Decision:** M5 starts with an ivory/ink/forest/brass identity, serif destination and day headings, and sans-serif UI. Future finished plans use an editorial Journal layout; live plans use an agent timeline rail and persistent budget panel. Both share light/dark tokens. No map or photo dependency is introduced. Theme follows system preference until a user saves a manual choice. Strong interactive borders and focus outlines are contrast-tested; status tints use AA text in both themes. Agents use icon, label, and status text, and budget categories pair labels with patterns.
- **Rationale:** The editorial visual character and operational live state can coexist without splitting tokens or relying on imagery, hue alone, or color-only status cues.

## ADR-021: Backend-Reported Budget Revision Detail in SSE
- **Decision:** Each `budget_checked` event includes the currency, active category allocation, and deterministic actual category amounts. The frontend renders the values directly for each revision and does not infer budget allocations or calculate trip totals.
- **Rationale:** The final plan reports actual totals but does not retain a per-revision allocation snapshot. Including the snapshot in the event stream provides an auditable live comparison while keeping money math in the backend.

## ADR-022: Preserve Activity Provenance in Scheduled Items
- **Decision:** `ActivityItem` carries the originating candidate's `source` through sequencing and the generated OpenAPI type. The frontend uses that field to show a Demo data badge only for mock-sourced itinerary items.
- **Rationale:** Scheduled activities should retain the same data provenance available on selected flights and stays so the UI can label mock data without inferring provider mode.

## ADR-023: Supabase JWT Verification and User-Scoped Persistence
- **Decision:** FastAPI verifies Supabase access tokens locally. Asymmetric signing uses a cached Supabase JWKS set and refreshes once for an unknown `kid`; HS256 is available only when explicitly selected and its JWT secret is configured. Database access uses the anon key plus the caller's bearer JWT through the Supabase REST API, so RLS remains the authorization boundary. The background run retains that user's access token only until its writes finish, batches agent events off the event loop, and reports persistence failures through a user-facing warning while allowing graph execution to finish. Final plan, itinerary, status, and event-log writes are isolated stages; failures are logged with sanitized PostgREST diagnostics. Event batches use `on_conflict=trip_id,seq` with `resolution=ignore-duplicates` to make retries idempotent. A persistence failure never retries through the unscoped root repository and never converts a completed graph into a failed run. Only development error events include allowlisted stage and error codes.
- **Rationale:** Local signature verification avoids an Auth request for every API call. A user-scoped REST request preserves RLS without elevated credentials. The API currently receives no refresh token, so a long-running graph may outlive its access token; this design makes that write failure visible and does not silently switch to a privileged identity. Stage-level diagnostics identify the failing write without exposing credentials to API clients.

## ADR-024: Supabase SSR Sessions and Authenticated Frontend API Access
- **Decision:** The Next.js 16 frontend uses `@supabase/ssr` browser and server clients backed by secure SSR cookies. `src/proxy.ts` refreshes sessions and gates trip routes, while the protected trips layout validates claims as a second server-side guard. Only the public anon/publishable key is configured in the frontend. API and fetch-based SSE requests attach the current bearer token, refresh and retry exactly once on 401, then clear the local session and redirect to login if authorization still fails; 403 responses are not retried. The saved-trip dashboard reads the caller-owned list and currency from the backend and confirms deletion before sending it.
- **Rationale:** Cookie-backed SSR sessions support server-rendered route protection and session refresh without hand-managed local storage. Retrying a single refreshed request handles expired access tokens while bounding auth loops and preserving RLS as the backend authorization boundary.

## ADR-025 — Supabase certificate trust and JWT diagnostics

FastAPI loads the public JWKS on first use, caches signing keys for ten minutes and refreshes once for an unknown `kid`. The verifier checks the signing algorithm, signature, issuer, audience, subject and expiry. It allows 30 seconds of clock skew by default, configurable from 0 to 60 seconds. The same policy applies to issued-at and not-before times.

On Windows, Supabase Auth discovery and REST use Python's verified system TLS context. Explicit HTTPX CA settings still take precedence. On this host HTTPX's default CA bundle rejected the certificate chain before verification could begin. Windows trusted roots successfully verified it.

The verifier logs a reason and bounded diagnostic fields. Only explicitly configured development backends return a reason in `error.details[0].reason`. A development frontend accepts only known reason codes on the final 401 and on the login page. A second rejection still ends the session under ADR-024. This distinguishes discovery failures from expired sessions while keeping token contents out of redirects.

## ADR-026: Visible planner outcomes and persisted trip recovery

The planner only treats populated validation messages as failures, focuses the first invalid field, and reports API failures beside the submit button. Persisted UUIDs are returned as 32-character hexadecimal IDs; trip reads also accept dashed UUIDs. A queued or running persisted trip without a live event bus is marked failed with an interruption message when read. Completed trips continue to load from the repository after a backend restart.

## ADR-027: Persistence Recovery and Development Diagnostics

PostgREST bulk inserts use a uniform set of keys, with absent itinerary fields sent as null. The final plan is written before itinerary rows, status, and logs so a partial save can still reopen. If an itinerary or log batch fails, each row is attempted once separately; log retries retain the `on_conflict=trip_id,seq` target and duplicate-ignore preference. A completed plan remains available with a generic save warning if any write fails. In development, the warning carries sanitized stage, HTTP status, Postgres code, message, details, and hint in a collapsed frontend section. Production trip reads remove those diagnostics, including on records originally saved in development. This gives developers the failing PostgREST response without showing credentials or changing the user's plan status.

## ADR-028: Reproducible Planner Evaluation

The evaluation uses the production graph, mock providers and FakeLLM with an injected fixed date and seeded requests. Budgets are relative to the same feasibility probe as the app. Canonical result JSON excludes volatile timestamps and runtime; an adjacent timing file retains measured per-plan runtime. A rerun compares canonical scenario results byte for byte. Quality violations remain visible rather than changing planner behavior to improve reported scores. CI compares a smaller workload against the first full measured baseline. FakeLLM adversarial checks do not establish real-model injection resistance. M7 is intentionally deferred; mock providers remain the current product data source.

## ADR-029: Independent Exhaustive Oracle and Transient Recovery

Round 1b supersedes ADR-028's probe-derived labels. An evaluation-only oracle enumerates all mock flight/stay pairs and activity subsets, and uses exhaustive daily order/assignment search with memoization. It imports neither feasibility math nor the sequencer. Essential feasibility retains ADR-016's optional activities and the documented living reserve; daily activity target feasibility is a separate exact search. Maximum spend and maximum activity count are separate comparison objectives, not a general travel-quality score. Original shortfalls retain explicit assignment witnesses or an exhaustive infeasibility reason.

Natural workloads and scripted delayed-compliance revision coverage are reported separately. Cheapest-only and 1.00–1.03x budgets cannot guarantee two or three revisions when FakeLLM accepts revised ceilings in one round. Scripted ID-only choices exercise actual two-round, three-round, and cap-exhaustion graph paths without changing the revision limit. CI thresholds are derived from the new full measurements and their exact 60-case prefix.

Provider timeout/rate-limit typed errors are retryable; empty results remain non-retryable. Only the budget barrier writes pending retries; successful parallel workers append to the existing retry-success reducer. This fixes simultaneous recovery writes without weakening the one-retry bound. The sequencer fills daily minima in earlier-compatible-slot order before distance, then keeps proximity ordering for extras. This small quality correction intentionally refines ADR-001's proximity ordering.

## ADR-030 — Supabase guest sessions and storage limits

The landing and login pages use Supabase anonymous sign-in. A guest receives an authenticated session with a unique user ID and a signed is_anonymous claim. The existing ownership policies apply to guests and permanent users on trips, items and logs. FastAPI checks the verified claim before counting stored trips. The database trigger applies the same five-trip ceiling to direct REST inserts and serializes concurrent guest inserts by owner. An idempotent replay returns its existing trip and deleting a saved trip frees a slot.

The UI labels guest sessions and optionally sends a Turnstile token to Supabase Auth. Guest-to-account conversion is deferred because it requires an email verification and credential setup flow that preserves the guest user ID. The setup and retention procedures are in [DEMO_MODE.md](DEMO_MODE.md).

## ADR-031 — Explicit Gemini opt-in and attempt caps

Trip creation defaults to FakeLLM and the travel providers default to mock. Gemini requires backend LLM_MODE=gemini, configured credentials and a request with X-LLM-Mode set to gemini. GEMINI_DISABLED takes precedence. The frontend builds with the opt-in checkbox hidden by default and leaves it unchecked when enabled. A cap or disabled mode yields a visible message. Sample travel data remains marked when Gemini contributes to a plan.

Gemini reserves a call immediately before each SDK attempt, including worker retries and schema repairs. A lock protects the per-run limit during parallel workers. A SQLite write transaction enforces both per-user and instance-wide UTC day limits across runs and restarts. SDK retries are disabled so the app can count all attempts. If storage is unavailable the reservation fails closed. This design assumes one backend instance using a persistent usage database path.

## ADR-032 — Public demo API and browser hardening

Trip submissions are subject to both authenticated-user and client-IP rate limits, the existing concurrent-run cap, and a bounded request body. The IP resolver trusts forwarding only when explicitly configured for the proxy topology. The API allows exact CORS origins from configuration and sends restrictive response headers. Production Swagger UI and ReDoc are disabled while the OpenAPI document remains available.

Next.js sends CSP, MIME sniffing, referrer and frame protections. CSP allows explicit API and Supabase origins and optionally the Turnstile origin. The Cache Components static shell and theme initialization require inline scripts and styles. Production excludes unsafe-eval and blocks inline event handlers, embedding, and plugins.

## ADR-033 — Render container and single-instance deployment

Render is the default backend target under ADR-007. The Blueprint uses one manually scaled paid instance, one Uvicorn worker, a health probe and manual deploys. The runtime image runs without root privileges and receives deployment settings through the environment. The Vercel frontend calls the backend directly for SSE. Cloud Run remains an alternative with a one-instance target, instance-based billing and an explicit SSE request timeout.

Live graph tasks, replay buffers and throttling belong to one process. Supabase persists saved data across restarts. Operators should expect an active run to be interrupted by a restart and should apply updates during quiet periods. The deployment smoke test proves guest authentication, one mock plan, stream completion and rate limiting with a temporarily lowered limit, then removes the test trips.
