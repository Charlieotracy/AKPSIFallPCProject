# Jev layer (P5)

Wraps Jev (TypeSafe) so nobody else in the codebase calls it directly —
everything goes through [`decide()`](decide.py). See the "Where Jev fits"
and "Jev wrapper" sections of [jev-uw-team-plan.md](../../../../jev-uw-team-plan.md)
for the design this follows.

## What's here

- `questions.py` — the fixed library of the seven Jev questions (`route`,
  `ready`, `page_state`, `next_action`, `rank_fit`, `is_commit`, `success`).
- `thresholds.py` — per-question confidence thresholds and what to do below
  them. All placeholders at 0.8 per the plan; real numbers come from
  `evals/` once there's a labeled set per question and (eventually) a real
  Jev key to test against.
- `client.py` sends typed questions to the OpenRouter Decisions API when
  `OPENROUTER_API_KEY` is set in the backend environment. The default model
  is `typesafe/jev-1.14`. Set `OPENROUTER_JEV_MODEL` to select another
  compatible Jev decision model. The direct gateway settings remain available
  for installations using `JEV_API_KEY` and `JEV_API_BASE_URL`.
- `decide.py` validates typed answers, maps the fit score to 0–1, and
  records provider cost and latency. Provider failures use the configured
  fallback classifier. Missing credentials allow an offline heuristic.
- The backend owns the keys. The panel only calls the backend.

See the [OpenRouter Jev API guide](https://openrouter.ai/blog/tutorials/how-to-use-jev/).

## Running tests

```
cd backend
uv sync --extra dev
uv run pytest -q tests/test_decide.py
uv run python ../evals/harness.py   # eval baseline
```
