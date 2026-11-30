# Jev UW

![Jev UW demo: live UW course search for Fall 2026 and Spring 2027, then a verified CBTF fixture booking](docs/assets/jev-uw-live-demo.gif)

A UW-Madison scheduling assistant: a Chrome side panel plus a FastAPI backend. Ask in plain
language to find course sections, watch for open seats, or book a CBTF exam slot; it ranks the
options and books only what you confirm.

By default it runs **fully offline on fixture data**: no API keys, no UW site contacted, nothing
real booked. Optionally, course search can use **live UW data** read from your browser (above).
See [How Jev UW fits together](docs/overview.md) for the design.

## Prerequisites

- [uv](https://docs.astral.sh/uv/) (it installs Python 3.12 for you)
- Node.js 22 and npm
- Google Chrome
- Optional: Java 21 and Docker, only for the Java watch-service tests

## Run the app

```sh
./scripts/start-demo.sh
```

This builds the extension, migrates the local SQLite database, and serves the backend at
`http://127.0.0.1:8000`. Keep it on port 8000: the CBTF adapter only runs against that address.

Then load the extension:

1. Open `chrome://extensions` and turn on **Developer mode**.
2. Click **Load unpacked** and choose `extension/.output/chrome-mv3`.
3. Click the **Jev UW** toolbar icon to open the side panel. The header should say **Live**.

Try these (also available as quick actions in the panel):

| Prompt | What happens |
| --- | --- |
| `Find open sections of CS 354` | Ranked cards; full sections listed separately |
| `Watch CS 577 lecture 001 for an open seat` | A saved watch on LEC 001 |
| `Book my CS 354 midterm 1 at the CBTF on Dec 3, 2026 after 2pm` | Opens the saved exam page, ranks slots, books after you confirm |
| `Find a UHS appointment` | The official next step (not automated) |

To trigger a seat alert for the watch, open a seat in the fixture data, then press **Check now**
on the Watches tab:

```sh
curl -X POST localhost:8000/dev/fixtures/seats -H 'content-type: application/json' \
  -d '{"term_code": "1274", "class_number": 40017, "open_seats": 2}'
```

The full walkthrough is in [docs/demo-script.md](docs/demo-script.md)
([offline demo GIF](docs/assets/jev-uw-demo.gif)).

### Optional: live UW course search

```sh
COURSE_SOURCE=browser ./scripts/start-demo.sh
```

The side panel then reads UW's public course search from your browser (read-only, no cookies);
the backend only ranks what it returns.

1. Allow access when Chrome asks for `public.enroll.wisc.edu`. To grant it ahead of time, use
   Settings → **Test live course API**.
2. Pick **Fall 2026** or **Spring 2027** in the **Course semester** selector above the chat input.
   A semester named in your message wins, e.g. `Find sections of CS 354 for Spring 2027`.
3. Send `Find sections of CS 354`. Cards show the semester and "live UW data".

Seat watching and enrolling stay off for live data (they hand off). CBTF still uses the saved
fixture page.

### Optional: real models

Put keys in `backend/.env` (see `backend/.env.example`) and restart:

| Variable | Effect |
| --- | --- |
| `OPENROUTER_API_KEY` | Jev makes the routing, readiness, ranking and verification decisions |
| `ANTHROPIC_API_KEY` | Claude reads messages instead of the offline rules |

`GET http://127.0.0.1:8000/status` shows which mode is active.

## Run the tests

**Backend** (uses its own temporary database):

```sh
cd backend
uv sync --extra dev
uv run ruff check .
uv run pytest -q
```

**Extension:**

```sh
cd extension
npm ci
npm run compile   # type check
npm test          # vitest
npm run build
```

**End-to-end walkthrough** (with the backend running; it asserts every demo step and exits 1 on
a failure):

```sh
cd backend
uv run python scripts/demo_walkthrough.py --base-url http://127.0.0.1:8000
```

**Java watch service** (needs Java 21 and a running Docker daemon):

```sh
cd services/watch-service
./gradlew test
```

CI runs the backend suite on PostgreSQL 16 and SQLite, plus the extension and watch-service
checks (`.github/workflows/`).

## Repository layout

| Path | What |
| --- | --- |
| `backend/` | FastAPI app: chat, tasks, ranking, watches, confirmation ([README](backend/README.md)) |
| `extension/` | WXT/React side panel, background worker, CBTF fixture adapter ([README](extension/README.md)) |
| `fixtures/` | Synthetic course catalog and saved exam pages ([README](fixtures/README.md)) |
| `services/watch-service/` | Java Watch Service (future live seat poller) |
| `evals/` | Jev labeled test sets and harness |
| `shared/schemas/` | Exported OpenAPI contract |
| `docs/` | [Design guide](docs/overview.md), [demo script](docs/demo-script.md), [API contracts](docs/contracts.md), [team plan](jev-uw-team-plan.md) |

## Troubleshooting

- **Panel says "Backend offline":** check `curl localhost:8000/health`, or the URL in
  Settings → Backend connection.
- **CBTF booking can't open the exam page:** the backend must be on port 8000.
- **Start fresh:** stop the backend, delete `backend/jev_uw_local.db`, and rerun the start
  script.
