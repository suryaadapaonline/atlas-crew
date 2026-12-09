# Architecture Decision Records (Phase 0)

All Section 10 decisions are locked below for v1 so Milestone 1 onward has zero ambiguity.

## ADR-001: Activity vs. Stay Execution Order
- **Decision:** Run `flight_agent`, `accommodation_agent`, and `activity_agent` in **parallel**, then execute a deterministic **re-sequencing pass** in `manager_finalize` (`itinerary_sequencer.py`) to order daily activities by proximity to the selected stay and clip Day 1 / Day N windows to flight arrival/departure times.
- **Rationale:** Preserves true parallel multi-agent fan-out latency while still avoiding impossible airport-to-hotel/activity timing.

## ADR-002: LLM Model Tiering
- **Decision:** Start with a fast model tier (`gemini-2.5-flash` configurable via `GEMINI_MODEL`) for all agents behind the `LLMClient` protocol; promote Manager/Optimizer to a larger model only if M8 evals justify it.
- **Rationale:** Low latency, lower token cost during multi-round loops, and zero hardcoded model names.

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
