# Planner evaluations

Mock providers + FakeLLM; no network. INR only. Fixed clock: 2027-01-01
Seed 1; 300 scenarios. Tier counts: {'below_floor': 43, 'cheapest_only': 42, 'comfortable': 43, 'loose': 43, 'razor_thin': 43, 'tight': 43, 'very_tight': 43}.

| Metric | Measured |
|---|---|
| avoidable_minimum_pass | 0.9865771812080537 |
| budget_adherence | 1.0 |
| disagreements | [] |
| invariant_pass | 0.6070038910505836 |
| mean_activity_gap | 0.5875486381322957 |
| mean_spend_gap_minor | 1649430.6225680935 |
| oracle_quality_feasible_count | 149 |
| oracle_utilization | 0.9635305330205095 |
| outcomes | {'completed': 257, 'infeasible': 43} |
| precision | 1.0 |
| probe_oracle_agreement | 1.0 |
| recall | 1.0 |
| revisions | {'distribution': {'0': 139, '1': 161}, 'max': 1, 'mean': 0.5366666666666666, 'median': 1.0, 'p95': 1} |
| utilization | 0.8996448436891269 |
| violations | {'full_day_minimum': 101} |
| Byte identical canonical results | True |
| Runtime p50 / p95 seconds | 0.0625 / 0.0743 |

![Outcomes](diagrams/eval-outcomes.svg)

## Fault injection

| Fault | Results |
|---|---|
| empty_persistent | {'degraded': 1.0, 'outcomes': {'degraded': 75}, 'recovery': 0.0, 'retry_runs': 0, 'runs': 75, 'unhandled': 0} |
| empty_transient | {'degraded': 1.0, 'outcomes': {'degraded': 75}, 'recovery': 0.0, 'retry_runs': 0, 'runs': 75, 'unhandled': 0} |
| rate_limit_persistent | {'degraded': 1.0, 'outcomes': {'degraded': 75}, 'recovery': 0.0, 'retry_runs': 75, 'runs': 75, 'unhandled': 0} |
| rate_limit_transient | {'degraded': 0.0, 'outcomes': {'completed': 75}, 'recovery': 1.0, 'retry_runs': 75, 'runs': 75, 'unhandled': 0} |
| timeout_persistent | {'degraded': 1.0, 'outcomes': {'degraded': 75}, 'recovery': 0.0, 'retry_runs': 75, 'runs': 75, 'unhandled': 0} |
| timeout_transient | {'degraded': 0.0, 'outcomes': {'completed': 75}, 'recovery': 1.0, 'retry_runs': 75, 'runs': 75, 'unhandled': 0} |

## Independent exhaustive oracle

The oracle imports no app probe, budget math or sequencer. It enumerates every unfiltered flight/stay pair and every activity subset; an exact-cover search tries day assignments and exhaustively permutes each daily subset. No heuristic timeout/cutoff is used. Money remains integer minor units. The USD 18/person/day living reserve is independently implemented from the documented contract.
Essential feasibility permits zero activities (ADR-016); free activities tie for minimum cost. Daily quality feasibility is separate. Best-total means maximum spend under budget; best-activity-count is a separate maximum and need not occur in the same plan. Neither objective implies better flights, stays or real travel quality.

## Revision depth stress (scripted, separate from natural outcomes)

[{'delay': 2, 'revisions': 2, 'status': 'completed'}, {'delay': 3, 'revisions': 3, 'status': 'completed'}, {'delay': 99, 'revisions': 3, 'status': 'over_budget'}]

Budgets alone do not force deeper revisions: the guard can rebalance all category ceilings in one round and FakeLLM complies. Cheapest-only budgets equal the independent essential floor: only minimum-price flights/stays and zero-cost activities fit (ties allowed). Three scripted delayed-compliance flight selectors exercise actual graph paths for two revisions, three revisions and three-revision exhaustion; these are test coverage, not natural convergence statistics.

## Original 94 shortfalls

{'avoidable': 22, 'budget': 10, 'catalog_size': 62}

Each of the original 94 plans is classified at trip level: avoidable means an explicit in-budget assignment satisfies every applicable day target; otherwise the exhaustive search proves catalog, timing/pace or budget limits. A plan can have multiple missed days. Witness IDs, costs, and rerun outcomes are in result JSON. This replaces the prior conservative raw classification.

| City | Original tier | Classification counts |
|---|---|---|
| Bali | comfortable | {'avoidable': 4, 'catalog_size': 1} |
| Bali | loose | {'avoidable': 3} |
| Bali | tight | {'avoidable': 3, 'catalog_size': 2} |
| Bali | very_tight | {'budget': 2, 'catalog_size': 2} |
| Goa | comfortable | {'catalog_size': 3} |
| Goa | tight | {'catalog_size': 2} |
| Jaipur | comfortable | {'avoidable': 1, 'catalog_size': 2} |
| Jaipur | loose | {'avoidable': 1, 'catalog_size': 5} |
| Jaipur | tight | {'catalog_size': 4} |
| Jaipur | very_tight | {'budget': 1, 'catalog_size': 4} |
| Lisbon | comfortable | {'catalog_size': 2} |
| Lisbon | tight | {'catalog_size': 3} |
| Lisbon | very_tight | {'catalog_size': 3} |
| Nairobi | comfortable | {'catalog_size': 1} |
| Nairobi | loose | {'catalog_size': 3} |
| Nairobi | tight | {'avoidable': 3, 'catalog_size': 3} |
| Nairobi | very_tight | {'budget': 1, 'catalog_size': 2} |
| Paris | comfortable | {'catalog_size': 1} |
| Paris | tight | {'avoidable': 1} |
| Paris | very_tight | {'budget': 3, 'catalog_size': 1} |
| Seoul | comfortable | {'catalog_size': 3} |
| Seoul | loose | {'catalog_size': 3} |
| Seoul | tight | {'avoidable': 1, 'catalog_size': 1} |
| Seoul | very_tight | {'catalog_size': 2} |
| Tokyo | comfortable | {'catalog_size': 4} |
| Tokyo | loose | {'avoidable': 5, 'catalog_size': 2} |
| Tokyo | tight | {'catalog_size': 2} |
| Tokyo | very_tight | {'budget': 3, 'catalog_size': 1} |

The minimum-slot ordering fix resolves 21 of the original avoidable cases; 1 remain.

## New workload shortfalls by city and tier

| City | Tier | Classification counts |
|---|---|---|
| Bali | cheapest_only | {'budget': 3} |
| Bali | loose | {'catalog_size': 2} |
| Bali | razor_thin | {'catalog_size': 1, 'budget': 3} |
| Bali | very_tight | {'catalog_size': 1} |
| Goa | cheapest_only | {'budget': 2} |
| Goa | loose | {'catalog_size': 1} |
| Goa | razor_thin | {'catalog_size': 1} |
| Goa | tight | {'catalog_size': 1} |
| Goa | very_tight | {'budget': 4, 'catalog_size': 1} |
| Jaipur | cheapest_only | {'catalog_size': 1, 'budget': 1} |
| Jaipur | loose | {'catalog_size': 1} |
| Jaipur | razor_thin | {'catalog_size': 2} |
| Jaipur | tight | {'catalog_size': 3} |
| Jaipur | very_tight | {'catalog_size': 2} |
| Lisbon | cheapest_only | {'catalog_size': 3} |
| Lisbon | comfortable | {'catalog_size': 2} |
| Lisbon | loose | {'catalog_size': 2} |
| Lisbon | razor_thin | {'budget': 1} |
| Lisbon | tight | {'catalog_size': 3} |
| Lisbon | very_tight | {'catalog_size': 3, 'budget': 1} |
| Nairobi | cheapest_only | {'catalog_size': 2} |
| Nairobi | razor_thin | {'catalog_size': 1, 'budget': 1} |
| Nairobi | very_tight | {'catalog_size': 3, 'budget': 1} |
| Paris | cheapest_only | {'catalog_size': 2, 'budget': 1} |
| Paris | comfortable | {'catalog_size': 2} |
| Paris | loose | {'catalog_size': 2} |
| Paris | razor_thin | {'budget': 1} |
| Paris | tight | {'catalog_size': 2} |
| Paris | very_tight | {'budget': 1, 'catalog_size': 1} |
| Seoul | cheapest_only | {'budget': 3, 'catalog_size': 2} |
| Seoul | comfortable | {'catalog_size': 3} |
| Seoul | razor_thin | {'budget': 1, 'catalog_size': 2} |
| Seoul | tight | {'catalog_size': 2} |
| Seoul | very_tight | {'catalog_size': 4} |
| Tokyo | cheapest_only | {'budget': 2, 'catalog_size': 1} |
| Tokyo | comfortable | {'catalog_size': 2} |
| Tokyo | loose | {'catalog_size': 2, 'avoidable': 2} |
| Tokyo | razor_thin | {'budget': 3} |
| Tokyo | tight | {'catalog_size': 3} |
| Tokyo | very_tight | {'budget': 3, 'catalog_size': 1} |

Remaining avoidable findings require a different flight/window/candidate allocation; no general optimizer rewrite was made:
- Legacy eval-1-0274 (Tokyo, loose)
- New eval-1-0130 (Tokyo, loose): selected flight flt-prem-1-2027-06-14; oracle witness flight flt-budget-2-2027-06-14
- New eval-1-0298 (Tokyo, loose): selected flight flt-prem-1-2027-05-24; oracle witness flight flt-budget-2-2027-05-24

Fault suites use oracle-feasible scenarios. The probe succeeds, then the first worker call fails: transient faults occur once per provider, persistent faults recur. Empty results are measured separately because they do not have retryable-error semantics. Retry-run counts expose which suites exercised the retry-once policy.

## Adversarial candidates

{'changed': [], 'runs': 300}

FakeLLM ignores descriptions. This checks selection integrity, not Gemini prompt-injection resistance.

## Interpretation and reproduction

Unmet full-day targets are reported as quality violations, including candidate exhaustion and selection/sequencing limits, even when warned. Infeasible plans are excluded from invariant/adherence denominators. Missing totals count as adherence failures. Null means no applicable observations.

Run from the repository root: `backend\.venv\Scripts\python.exe -m evals.run --scenarios 300 --seed 1`.
Canonical JSON excludes volatile event timestamps, narrative and runtime. Per-plan runtime observations are in adjacent timing JSON. The same seed is rerun and canonical rows compared byte for byte.

CI compares the same 60-case prefix and seed against its measurements from the new full run. It also guards probe/oracle agreement, avoidable minima, transient recovery, zero new integrity violations and explicit revision-depth paths. Review full results and violations before deliberately running `--update-baseline`; commit the evidence and explanation. Thresholds are never relaxed automatically.

These figures describe this mock/FakeLLM workload, not real travel accuracy, Gemini quality, persistence or production latency.

Activity shortfalls include finite unique catalogs, tight budgets and flight windows. The sequencer now prioritizes earlier slots while filling minima, preserving distance ordering for extras. Remaining avoidable findings require broader flight/window or candidate allocation choices. The raw full-day target score includes unavoidable shortages; avoidable_minimum_pass excludes those proven shortages.

Optional live sample (never automatic): `backend\.venv\Scripts\python.exe scripts/eval_gemini_sample.py --scenarios 5 --call-cap 60`. At most 20 scenarios; the shared client counts all API attempts against one sample cap and stops after daily quota exhaustion. Live results are a small sample only.

CI configuration follows the official [Python](https://docs.github.com/en/actions/tutorials/build-and-test-code/python) and [Node.js](https://docs.github.com/en/actions/tutorials/build-and-test-code/nodejs) GitHub Actions guides. Hosted CI execution is unverified until the workflow is pushed by the operator.
