# Backend

Python 3.12 / FastAPI backend for the Jev UW scheduling assistant.

**Status:** app factory, `GET /health`, task model and state machine, `tasks` / `task_events`
tables with an Alembic migration, read-only `GET /tasks` and `GET /tasks/{id}`, and
`POST /chat` (route, extract, follow-up questions), all behind a local/test-only identity.
The Jev wrapper (`app/agent/jev/`) and orchestrator (`app/agent/orchestrator/`) are merged.
No watcher, WebSocket or booking code yet. Design and decisions:
[docs/designs/pr1-backend-foundation.md](../docs/designs/pr1-backend-foundation.md).

## Run locally

Requires Python 3.12 and [uv](https://docs.astral.sh/uv/).

```
cd backend
uv sync --extra dev
cp .env.example .env
uv run alembic upgrade head
uv run uvicorn app.main:create_app --factory --reload
curl localhost:8000/health          # {"status":"ok"}
```

Send a chat message (needs `ANTHROPIC_API_KEY` in `.env`; without it `/chat` answers 503):

```
curl -X POST localhost:8000/chat -H 'content-type: application/json' \
  -d '{"message": "reserve a cbtf slot for my midterm"}'
# {"outcome": "task", "reply": "Which course is the exam for?", "task": {..., "status": "needs_info", "version": 1}, ...}
curl -X POST localhost:8000/chat -H 'content-type: application/json' \
  -d '{"message": "CS 354", "task_id": "<task id>", "expected_version": 1}'
# {"outcome": "task", "reply": "Got it: your CS 354 Midterm at the CBTF. ...", "task": {..., "status": "ready", "version": 2}, ...}
```

Seed a few tasks for the dev user (refuses if any task exists):

```
uv run python scripts/seed_dev.py
curl localhost:8000/tasks
```

## Run tests

```
uv run pytest -q                    # SQLite (fresh temporary file)
TEST_DATABASE_URL=postgresql+asyncpg://user:pass@localhost:5432/jev_uw_test uv run pytest -q
```

Tests never use `DATABASE_URL` or `.env`. **Never point `TEST_DATABASE_URL` at a database you
want to keep:** every test deletes all rows afterwards.

## Configuration

Read from environment variables and an optional, git-ignored `backend/.env`.

| Variable | Values | Default | Rule |
| --- | --- | --- | --- |
| `APP_ENV` | `local`, `test`, `prod` | `prod` | Missing means production. |
| `DEV_IDENTITY_ENABLED` | `true` / `false` | `false` | Only allowed when `APP_ENV` is `local` or `test`; otherwise the app refuses to start. |
| `DATABASE_URL` | SQLAlchemy async URL | none | Unset or empty: `local`/`test` use `./jev_uw_local.db`; `prod` refuses to start. |
| `ANTHROPIC_API_KEY` | Claude API key | none | Needed by `POST /chat` (extraction, and the Jev fallback classifier). Unset: `/chat` answers 503. |
| `JEV_API_KEY` | TypeSafe key | none | Unset: every Jev decision uses the fallback classifier. |
| `JEV_API_BASE_URL` | URL | `https://api.typesafe.ai` | Unconfirmed until we have a key (see `app/agent/jev/README.md`). |

**Warning:** never set `APP_ENV` to `local` or `test` in a deployed environment. Those are the
only values that allow the dev identity.

## Notes for teammates

- Don't add `backend/pytest.ini`. pytest would ignore `[tool.pytest.ini_options]` in
  `pyproject.toml`, and the async tests would break.
- Change task statuses only through `app.services.tasks.transition()`. The allowed moves are the
  table in `app/domain/tasks.py`; `awaiting_confirm -> executing` is guarded and always refused.
- After merging changes to `pyproject.toml`, regenerate the lock with `uv lock`.

## CI

`.github/workflows/backend.yml` runs ruff, `alembic upgrade head` and `alembic check` on
PostgreSQL 16, then the test suite on PostgreSQL and on SQLite, for changes under `backend/`.
