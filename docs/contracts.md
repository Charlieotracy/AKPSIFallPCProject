# Contracts

Source of truth: the Pydantic models in `backend/app/schemas/`, exported to
`shared/schemas/openapi.json` (`backend/scripts/export_openapi.py`; `tests/test_openapi.py` fails
when it is stale). `extension/shared/types.ts` mirrors them by hand.

## HTTP (backend)

All routes except `/health` need identity: `Authorization: Bearer <token>`, or the dev user when
`DEV_IDENTITY_ENABLED` (local/test). Another user's task, candidate or watch is 404.

| Route | Purpose |
| --- | --- |
| `GET /health`, `GET /status` | liveness; active modes (extraction, decisions, course source, fixtures, watcher) |
| `POST /chat` | route + extract; creates a task (`needs_info` or `ready`) or answers a follow-up. Optional `course_term` (`"1272"` Fall 2026 / `"1274"` Spring 2027) sets a course task's `params.term`; a semester named in the message wins, then `course_term`, then the saved preference |
| `GET /tasks`, `GET /tasks/{id}` | the user's tasks (`outcome` holds a handoff or reservation) |
| `POST /tasks/{id}/run` `{expected_version}` | start a ready task (see table below) |
| `POST /tasks/{id}/adapter-result` | CBTF: the extension posts `page_state` + slots read from the page |
| `POST /tasks/{id}/course-result` | live courses (`COURSE_SOURCE=browser`): the extension posts the course and trimmed packages it read from UW's public course search; the backend ranks them. A `course.term_code` other than the task's semester gets no cards; other-term packages are dropped |
| `POST /tasks/{id}/resume` | after the user signs in (`awaiting_login -> searching`) |
| `POST /tasks/{id}/select` / `unselect` | pick a card (`candidates -> awaiting_confirm`, or a handoff for courses) / go back |
| `POST /tasks/{id}/confirm` `{candidate_id, expected_version, confirmed: true}` | issue a single-use confirm token |
| `POST /tasks/{id}/commit` `{candidate_id, confirm_token}` | consume the token; `awaiting_confirm -> executing`; else 403 |
| `POST /tasks/{id}/booking-result` | extension posts the result page; backend verifies → `done` / `handed_off` / `failed` |
| `GET /tasks/{id}/candidates`, `GET /tasks/{id}/reservation.ics` | ranked cards; calendar file |
| `GET/POST /watches`, `PATCH/DELETE /watches/{id}`, `POST /watches/{id}/check` | seat watches |
| `GET /alerts[?pending=true]`, `POST /alerts/{id}/ack` | seat-open alerts (one per opening) |
| `GET/PUT /preferences` | `preferred_time`, `avoid_fridays`, `notification_channel`, `course_term` (`"1272"`/`"1274"`/null). PUT is partial: omitted fields keep their values |
| `GET /fixtures/prairietest/{page}`, `POST /dev/fixtures/seats`, `POST /dev/fixtures/reset` | local/test only |

Errors: 401 identity, 403 confirmation required, 404 not found, 409 stale version or wrong
status, 422 invalid body, 503 assistant unavailable. Bodies are `{"detail": "..."}`.

`run` by module:

| Module / kind | Result |
| --- | --- |
| courses search | `searching -> done`, ranked candidates (`data.group`: `result` or `alternative`) |
| courses book | `searching -> candidates`; select → `handed_off` (enroll yourself) |
| courses watch | `watching` + a watch (scoped to the named section, or the course) |
| courses search/book, `COURSE_SOURCE=browser` | `searching` + `adapter: {site: "enroll_live", op: "search", query, designation, term_code, term_name}`; the extension answers with `course-result`. Only 1272/1274 are searched; another named semester ends with an "isn't available" reply |
| courses watch, `COURSE_SOURCE=browser` | `handed_off` (`live_watch_not_built`) |
| cbtf search/book | `searching` + `adapter: {site: "prairietest_fixture", op: "search", path}` |
| cbtf watch, uhs, tickets | `handed_off` with `handoff: {reason, message, url, phone}` |

## Extension runtime messages (`extension/lib/messages.ts`)

| From → to | Message | Reply |
| --- | --- | --- |
| panel → background | `adapter:search {path}` | `{ok, result: {pageState, candidates}}` |
| panel → background | `adapter:book {path, taskId, candidateId, slotId, confirmToken}` | `{ok, result: BookResult}` |
| background → content | `cbtf:search` / `cbtf:book` | as above |
| content → background | `cbtf:authorize {taskId, candidateId, confirmToken}` | `{ok}`: background called `/commit` |
| panel → background | `alerts:poll` | deliver pending alerts as notifications now |

The background accepts `adapter:*` only from this extension's own pages (side panel, or
`sidepanel.html` in a tab) and `cbtf:authorize` only from the local fixture page.
