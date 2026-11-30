# Evals (P5)

Labeled datasets and a harness for the four decisions in P5's scope, per
[jev-uw-team-plan.md](../jev-uw-team-plan.md): "P5's four labeled sets:
routing messages, readiness cases, page states (from fixtures), commit vs
non-commit actions."

## Datasets

| File | Question | n | Notes |
|---|---|---|---|
| `datasets/routing_v1.jsonl` | `route` | 36 | Hand-written sample messages across all five routes (`courses`/`uhs`/`cbtf`/`tickets`/`other`), including a few deliberately ambiguous ones (e.g. "parking tickets" → `other`, not `tickets`). |
| `datasets/readiness_v1.jsonl` | `ready` | 20 | Synthetic param dicts per module; some have a missing optional field but are still `ready: true` on purpose — readiness is a judgment call, not just "no nulls". |
| `datasets/page_state_v1.jsonl` | `page_state` | 15 | Synthetic descriptions of saved-page states. |
| `datasets/commit_v1.jsonl` | `is_commit` | 18 | Synthetic click-target descriptions. Biased toward labeling ambiguous actions `true` to match the "false positives are fine; misses are not" rule. |

## Running the harness

From the repository root, run these commands after installing the backend dependencies.

```sh
backend/.venv/bin/python evals/harness.py
backend/.venv/bin/python evals/harness.py --live
backend/.venv/bin/python evals/harness.py --live commit
```

The default uses the original heuristic classifier. The live option sends the
versioned synthetic cases to OpenRouter using the backend's
`OPENROUTER_API_KEY` and `OPENROUTER_JEV_MODEL`. It stops if Jev is unavailable.
Each run reports accuracy, case counts and accuracy by confidence bucket.

## Recorded fixture evaluation

Measured on November 30, 2026, against `typesafe/jev-1.14`.

| Dataset | Cases | Offline correct | Live Jev correct |
|---|---:|---:|---:|
| Routing | 36 | 31 | 36 |
| Readiness | 20 | 12 | 16 |
| Page state | 15 | 7 | 11 |
| Commit detection | 18 | 10 | 17 |

Jev identified every labeled commit in this sample. Its one commit-classification
error flagged a non-commit for confirmation. The booking path still requires
explicit authorization enforced by the backend for every fixture reservation.
