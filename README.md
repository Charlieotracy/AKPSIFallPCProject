# AKPSIFallPCProject

Repo for AKPsi Fall 26 PC Project: **Jev UW**, a UW-Madison scheduling assistant (Chrome side
panel + FastAPI backend). Plan: [jev-uw-team-plan.md](jev-uw-team-plan.md).

| Path | What |
| --- | --- |
| `backend/` | FastAPI backend: chat, tasks, ranking, watches, confirm tokens ([README](backend/README.md)) |
| `extension/` | WXT/React side panel, background worker, CBTF fixture adapter ([README](extension/README.md)) |
| `fixtures/` | Synthetic course catalog and saved exam-scheduling pages ([README](fixtures/README.md)) |
| `services/watch-service/` | Java Watch Service (enroll API client; future live poller) |
| `evals/` | Jev eval datasets and harness |
| `shared/schemas/` | Exported OpenAPI contract |
| `docs/` | [demo script](docs/demo-script.md), [contracts](docs/contracts.md), [course API](docs/course-api.md), [frontend](docs/frontend.md) |

Local demo: `./scripts/start-demo.sh` (backend on port 8000), then load
`extension/.output/chrome-mv3` unpacked in Chrome. Runs fully offline with no keys; nothing
real is booked.
