# Atlas Crew AI interview notes

All evaluation results here come from the compiled planner running on mock data with FakeLLM. The decision references point to the [architecture decision records](DECISIONS.md).

## 1. Candidate-ID selection and code-owned prices

Flight, stay, and activity providers return typed candidate records with IDs and prices. The LLM returns candidate IDs for selections, and the worker validates each ID against the set it actually received. The backend resolves the selected records and computes the totals from their costs. An unknown ID fails that worker and can produce a degraded plan that preserves the other workers' valid results. See ADR-010 and ADR-017.

**Trade-off.** Typed IDs make selections traceable to their source, at the cost of restricting the model to the candidates the adapter exposes.

- **Can the model influence the budget?** It can choose a candidate or suggest a trade-off. Code translates validated allocation and revision advice into category ceilings, then computes and checks every monetary total.
- **What if a candidate description contains misleading instructions?** The selection validator enforces membership in the candidate set. A misleading description could still influence which valid ID a model picks. On mock data with FakeLLM, injected descriptions left selections and costs unchanged because FakeLLM ignores descriptions.

## 2. Integer minor-unit money

The planner stores and adds money as integers in the trip currency's minor unit, such as paise or cents. `money.py` handles currency-specific conversion and formatting, including whole-yen JPY. `budget_math.py` owns cost breakdowns, category ceilings, and comparisons against the requested budget. The final activity total comes from the scheduled items after sequencing. See ADR-003 and ADR-017.

**Trade-off.** Exact integer arithmetic makes totals reproducible. Currency scale and rounding still need explicit rules at input and conversion boundaries.

- **Where does rounding happen?** Backend major-unit conversion uses `Decimal` and rounds half up once into the currency's minor unit. The planner then sums the resulting integers.
- **Do the INR evals cover other currencies?** The seeded workload on mock data with FakeLLM uses INR. The application also supports USD, EUR, GBP, and JPY in its money helpers.

## 3. Deferred LangGraph fan-in

The initial Manager node starts Flight, Stay, and Activity in parallel. Later revisions use LangGraph `Send` to dispatch just the workers affected by the revised ceilings. Each worker points to `budget_check`, which is registered with `defer=True` so it waits for the work dispatched in that round. That barrier reconciles the selected activities against the actual flight window and stay, then recomputes the cost. See ADR-009 and ADR-017.

**Trade-off.** Targeted reruns preserve usable selections and avoid repeating work. Shared graph state needs clear writers and reducers wherever workers can finish concurrently.

- **Why not wire all three workers into a static list edge?** A static edge waits for all three named sources. A round that reruns just Flight would leave the barrier waiting for Stay and Activity.
- **Does the budget check still run with a single worker retry?** Yes. The deferred node can run once the dispatched retry finishes, using the retained results from the other workers.

## 4. Bounded budget revision loop

After a complete round goes over budget, the Budget agent proposes trade-offs and the Manager validates or replaces the advice using deterministic budget rules. Only `manager_revise` increments `revision_count`, and it dispatches any affected workers under the revised ceilings. The demo and eval configuration allows three budget revisions, after which a plan still above budget returns `over_budget`. Provider retries and the one-time activity enrichment pass have their own bounds. See ADR-013, ADR-016, and ADR-029.

**Trade-off.** The cap bounds the amount of budget negotiation. The planner can stop with an explicit over-budget result even when a different candidate combination would fit.

- **Did the planner naturally need all three rounds?** In the seeded run on mock data with FakeLLM, the maximum was one revision. Separate scripted selection on mock data exercised completion after two and three revisions and an `over_budget` result after exhausting three.
- **Where is the cap enforced?** The graph checks the configured cap before routing from `budget_check` to the Budget agent. Three is the default and maximum. `MAX_REVISIONS` accepts integers from 1 to 3.

## 5. Supabase RLS and the user-scoped client

FastAPI verifies the Supabase bearer JWT and uses the caller's token for Supabase REST reads and writes. PostgreSQL ownership policies apply to trips, itinerary items, and agent logs, including parent-trip ownership checks for the child rows. A guest receives an authenticated anonymous session with its own user ID, so the same ownership policies apply. The background run retains the caller's token until its writes finish and surfaces a save warning if persistence fails. See ADR-006, ADR-023, and ADR-030.

**Trade-off.** Keeping database operations under the user's identity preserves RLS as the authorization boundary. A background write can fail if that access token expires during the run.

- **What if the API accidentally omits an owner filter?** With the user-scoped token, RLS still evaluates the caller's identity against row ownership on the protected tables.
- **What happens when the background token expires?** The current process can still return the generated plan and a save warning. What can be reopened after a restart depends on which writes succeeded.

## 6. SSE replay

FastAPI starts planning in a background task, so a stream disconnect leaves the run active. Events receive increasing sequence IDs when published, and the browser reconnects with `Last-Event-ID` to request events after its cursor. The browser deduplicates events by sequence and applies them in order. Active replay buffers expire, and completed trips can replay event rows that were successfully persisted to Supabase. See ADR-018, ADR-019, and ADR-023.

**Trade-off.** SSE fits a one-way progress stream with simple reconnects. The process-local buffer ties active replay to a single backend worker.

- **What happens if the backend restarts mid-run?** The active task and its in-memory buffer are lost. A previously saved queued or running record is marked interrupted when read.
- **Why use fetch-based SSE?** The client can send the bearer token and replay cursor as headers and handle authentication refresh through the same client path as other API requests.

## 7. Independent eval oracle

The evaluation oracle independently enumerates flight and stay pairs, activity subsets, and daily assignments and orderings within the mock catalogs. It implements the living reserve and scheduling contract separately from the app's feasibility probe, budget math, and sequencer. Essential feasibility asks whether flights, a stay, and the living reserve fit the budget, with activities optional. A second search asks whether an in-budget schedule can meet the daily targets and returns a witness when it can. See ADR-029 and the [evaluation report](EVALS.md).

**Trade-off.** Exhaustive search gives reproducible feasibility labels for these finite catalogs. The search grows with the number of candidates and is kept in the eval harness.

- **How do you explain 98.66% alongside 60.70%?** On mock data with FakeLLM, 98.66% (147/149) measures the full-day minimum on cases where the oracle found a schedule meeting the applicable daily targets. The raw invariant pass rate on mock data with FakeLLM is 60.70% (156/257) across all essentially feasible cases, counting full-day misses even when they are unavoidable.
- **What does a feasibility witness tell you?** It gives a concrete flight, stay, and activity assignment that meets the modeled constraints within budget. The modeled constraints include flight windows and pace limits. They omit venue opening hours and travel time between activities.

## 8. Bugs the eval harness found

Fault injection on mock data with FakeLLM exposed two issues. Workers did not mark provider timeouts and rate limits as retryable, and parallel successful retries could collide by clearing the same `pending_retries` field. The fix recognizes the two typed errors, gives `budget_check` sole ownership of pending retries, and merges worker successes through the existing reducer. The oracle also exposed a sequencing issue where a proximity-first choice could consume a later slot too early and leave a daily minimum unmet. The sequencer now fills earlier compatible slots first while meeting minima and uses proximity ordering for extras. See ADR-029.

**Trade-off.** A targeted retry improves recovery for typed errors while keeping attempts bounded. Filling earlier slots can favor a farther activity, and the ordering fix operates within the already selected candidates.

- **What improved after the fixes?** On mock data with FakeLLM, transient timeouts and rate limits each recovered in 75/75 injected cases. The sequencing change resolved 21 of the original 22 oracle-confirmed avoidable shortfalls on mock data with FakeLLM.
- **What still fails?** A transient empty result recovered in 0/75 cases on mock data with FakeLLM because empties stay outside the retry policy. Two avoidable misses on the newer mock data / FakeLLM workload had oracle witnesses with a different flight, beyond what reordering the chosen activities could fix.
