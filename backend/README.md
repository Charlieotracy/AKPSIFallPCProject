# Backend

Python 3.12 / FastAPI backend for the Jev UW scheduling assistant.

**Status:** chat (route, extract, follow-ups), task state machine, course search over a fixture
catalog with preference ranking, persistent seat watches with deduplicated alerts, CBTF booking
against a **saved local fixture page** with backend-enforced confirmation, `.ics` export,
honest handoffs for everything not automated, bearer-token auth. Design notes:
[docs/designs/pr1-backend-foundation.md](../docs/designs/pr1-backend-foundation.md); API
contract: [docs/contracts.md](../docs/contracts.md); demo: [docs/demo-script.md](../docs/demo-script.md).

## Modes

| Configured | Extraction | Jev decisions (`route`, `ready`, `rank_fit`, `success`) |
| --- | --- | --- |
| nothing | offline rules (`app/agent/offline.py`) | offline rules |
| `OPENROUTER_API_KEY` or `JEV_API_KEY` | offline rules | configured Jev decider (fallback classifier on outage) |
| `ANTHROPIC_API_KEY` too | Claude | configured Jev decider |

`GET /status` reports the active modes (never keys). Course data is always the synthetic
fixture catalog (`fixtures/courses/catalog.json`): the live enroll API is not called (CloudFront
403, no DoIT permission yet; see [docs/course-api.md](../docs/course-api.md)).

## Run locally

Requires Python 3.12 and [uv](https://docs.astral.sh/uv/). For the full demo (backend + built
extension) use `./scripts/start-demo.sh` from the repo root (port 8000). By hand:

```
cd backend
uv sync --extra dev
cp .env.example .env               # first time only
uv run alembic upgrade head        # creates/updates ./jev_uw_local.db (needs revision 0002)
uv run uvicorn app.main:create_app --factory --port 8000
curl localhost:8000/health         # {"status":"ok"}
curl localhost:8000/status         # modes, as the dev user
```

The extension's CBTF content script only matches `http://127.0.0.1:8000/fixtures/prairietest/*`
and `http://localhost:8000/...`, so run the backend on port 8000 for the CBTF flow.

Reproducible walkthrough (asserts every step; exits 1 on a mismatch):

```
uv run python scripts/demo_walkthrough.py --base-url http://127.0.0.1:8000
```

It creates tasks/a watch for the dev user and changes then resets fixture seat counts.

## Auth

`Authorization: Bearer <token>` is checked first; an invalid or revoked token is 401 even when
the dev identity is on. Without a header, `DEV_IDENTITY_ENABLED=true` (local/test only) means the
`dev-user`. `APP_ENV=prod` refuses the dev identity, so every request needs a token.

```
uv run python scripts/create_token.py --user alice --label "alice laptop"   # prints it once
uv run python scripts/create_token.py --user alice --revoke
```

Only SHA-256 hashes are stored. Paste the token into the side panel's Settings.

## Confirmation rule

`awaiting_confirm -> executing` is reachable only through `POST /tasks/{id}/commit`, in the
transaction that consumes a confirm token issued by `POST /tasks/{id}/confirm` (sent only by the
panel's Confirm button with `"confirmed": true`). A token is random, stored hashed, bound to the
user, task and selected candidate, single-use, expires after `CONFIRM_TOKEN_TTL_SECONDS`, and
is revoked by re-confirming or going back. Any mismatch is the same 403 and changes nothing.
`transition()` itself always refuses the edge. The extension's content script asks the backend
to commit before it clicks Reserve, so no click happens without a consumed token.

## Run tests

```
uv run ruff check .
uv run pytest -q                    # SQLite (fresh temporary file)
TEST_DATABASE_URL=postgresql+asyncpg://user:pass@localhost:5432/jev_uw_test uv run pytest -q
uv run python scripts/export_openapi.py   # after API changes; tests/test_openapi.py checks it
```

Tests never use `DATABASE_URL` or `.env`. **Never point `TEST_DATABASE_URL` at a database you
want to keep:** every test deletes all rows afterwards.

## Configuration

Read from environment variables and an optional, git-ignored `backend/.env`.

| Variable | Default | Rule |
| --- | --- | --- |
| `APP_ENV` | `prod` | `local`, `test` or `prod`. Missing means production. Fixture pages and `/dev/*` exist only in `local`/`test`. |
| `DEV_IDENTITY_ENABLED` | `false` | Only allowed when `APP_ENV` is `local` or `test`; otherwise the app refuses to start. |
| `DATABASE_URL` | none | Unset: `local`/`test` use `./jev_uw_local.db`; `prod` refuses to start. |
| `ANTHROPIC_API_KEY` | none | Set: Claude extraction. Unset: offline extraction. |
| `OPENROUTER_API_KEY` / `OPENROUTER_JEV_MODEL` | none / `typesafe/jev-1.14` | Jev via OpenRouter Decisions. |
| `JEV_API_KEY` / `JEV_API_BASE_URL` | none | Direct Jev gateway. |
| `WATCHER_ENABLED` | `true` | In-process seat watcher loop. |
| `WATCH_POLL_SECONDS` | `60` | Per-watch interval (15–3600), plus jitter and error backoff. |
| `CONFIRM_TOKEN_TTL_SECONDS` | `300` | Confirm token lifetime (30–3600). |
| `COURSE_SOURCE` | `fixture` | `browser`: course searches use live UW data fetched by the extension (`docs/course-api.md`). Watches then hand off. |
| `FIXTURES_DIR` | `<repo>/fixtures` | Fixture catalog and saved pages. |

**Warning:** never set `APP_ENV` to `local` or `test` in a deployed environment.

## Notes for teammates

- Don't add `backend/pytest.ini` (pytest would ignore `[tool.pytest.ini_options]`).
- Change task statuses only through `app.services.tasks` (`transition` / `apply_transition`);
  multi-step workflows live in `app.services.actions`, which owns its transactions.
- After merging changes to `pyproject.toml`, regenerate the lock with `uv lock`.
- Seat watches poll the fixture source in-process. The Java Watch Service
  (`services/watch-service/`) is the planned live poller once UW API access exists.

## CI

`.github/workflows/backend.yml` runs ruff, `alembic upgrade head` and `alembic check` on
PostgreSQL 16, then the test suite on PostgreSQL and on SQLite, for changes under `backend/`.
