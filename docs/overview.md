# How Jev UW fits together

A guide for someone new to the project. It explains what the system does, what each piece is,
how a request travels through all of them, and who built what. Read it top to bottom once; after
that, the code map (§6) and glossary (§9) are the quick references.

Related docs: [demo-script.md](demo-script.md) (run the demo), [contracts.md](contracts.md)
(every endpoint and message), [jev-uw-team-plan.md](../jev-uw-team-plan.md) (original plan).

---

## 1. What the product does

A UW-Madison student types something like *"Find open sections of CS 354"* or *"Book my CS 354
midterm at the CBTF Thursday after 2"*. The assistant:

1. figures out what they want;
2. finds the options;
3. ranks them against the student's preferences;
4. books the one they explicitly confirm, or tells them the right next step when it can't.

It covers four areas ("modules"):

| Module | Real-world system | What this build does |
| --- | --- | --- |
| `courses` | Course Search & Enroll | Searches a **fixture** catalog, ranks sections, watches for open seats |
| `cbtf` | Computer-Based Testing Facility exam slots | Books on a **saved fixture page** with enforced confirmation |
| `uhs` | University Health Services | Explains how to book (online or by phone) |
| `tickets` | Badgers athletics tickets | Points to official channels; never buys |

**Why a Chrome extension?** All the real UW sites need a NetID + Duo login. An extension runs
inside the student's own browser, where they're already logged in. The project never handles
passwords.

**Why "fixtures"?** We have no permission to automate the live UW sites yet (§8). So the demo
uses saved or synthetic copies of their data and pages, called **fixtures**, and every flow is
real code running against fake data.

---

## 2. Who built what

| Area | Person | What they delivered |
| --- | --- | --- |
| Side panel UI (P1) | **Arya Nathan** | Chat screen, option cards, confirm dialog, Watches and Settings pages, a mock "Demo" mode, the first API client |
| Backend core (P2, tech lead) | **Krishiv Thakkar** | FastAPI app, database tables and migrations, the task **state machine**, CI |
| Backend services (P3) | **Rohan Nuthi** | Java Watch Service skeleton and UW course-API client, and research into how that API works and why we can't call it yet |
| Conversation (P4) | **Jeffrey Yao** | Turning a message into structured parameters (Claude), follow-up questions, reply wording, `POST /chat` |
| Jev layer + evals (P5) | **Ari Bajaj** | `decide()` (the one door to Jev), the question library, thresholds, labeled test sets |
| Site integrations (P6) | **Charlie Tracy** | Repo setup. The browser-automation part was not on any branch; it was built in the integration (§4.3) |
| Final integration | **nav k**, with Claude Code | Real Jev through OpenRouter, live evals, start script, CI. The integration commit `2266dca` connected everything (§4–5) |

How good is real Jev? On the team's labeled tests (`evals/README.md`):

| Eval set | Live Jev | Offline rules |
| --- | --- | --- |
| Routing | 36/36 | 31/36 |
| Commit detection | 17/18 | 10/18 |

Jev never missed a real commit.

---

## 3. The pieces, in plain English

```
 ┌──────────────── Chrome (student's browser) ────────────────┐
 │                                                             │
 │  Side panel  ◄──messages──►  Background worker ◄──► Content │
 │  (the chat UI)               (extension's helper)    script  │
 │                                      │              (runs    │
 │                                      │              inside a │
 │                                      │              web page)│
 └──────────────────────────────────────┼──────────────────────┘
                                        │ HTTP + login token
                                        ▼
 ┌──────────────────────── Backend (FastAPI) ──────────────────┐
 │ chat → understand → task → search/rank → confirm → book     │
 │ uses: database · Jev (decisions) · Claude or offline rules  │
 │       (reading the message) · course data · seat watcher    │
 └─────────────────────────────────────────────────────────────┘
```

### Extension pieces (`extension/`)

Chrome extensions are split into parts that can't call each other directly, so they pass
**messages**:

- **Side panel**: the chat window docked beside the page. It's a normal React app and the only
  thing the student touches. It calls the backend over HTTP.
- **Background worker**: an invisible script Chrome starts when needed. It opens tabs, relays
  messages, and pops up notifications. Only it can talk to tabs.
- **Content script**: code Chrome injects into a specific web page. It can read and click that
  page, but it can't see the side panel. Ours runs on exactly one page: the saved CBTF fixture.

### Backend pieces (`backend/`)

- **API routes** (`app/api/`): the URLs the panel calls.
- **Task**: one database row per request, with a **status** (`ready`, `searching`,
  `candidates`…). The **state machine** (`app/domain/tasks.py`) lists which status changes are
  legal, so a task can't skip steps.
- **Candidates**: the options found for a task (sections, exam slots), each with a fit score.
- **Jev**: a model that answers short, bounded questions with a probability ("which module is
  this?", "how well does this option fit?"). It doesn't write text.
- **Claude or offline rules**: reads the message into structured fields ("course: CS 354,
  open_only: true"). With no API key, deterministic rules do it instead, so the demo runs free
  and gives the same answers every time.
- **Seat watcher**: a background loop that re-checks watched sections and records an alert when
  a seat opens.

---

## 4. Follow a request end to end

### 4.1 "Find open sections of CS 354" → ranked cards

1. **Panel** sends `POST /chat {message}` (`lib/api.ts`, Arya's UI).
2. **Route.** The backend asks Jev "which module?" through `decide()` (Ari). With no Jev key,
   `OfflineDecider` answers from keywords. Result: `courses`.
3. **Extract.** Claude, or `OfflineLLM` with no key, fills the courses schema (Jeffrey):
   `{course: "CS 354", open_only: true}`.
4. **Create task.** Nothing required is missing, so a task is saved in status `ready` (Krishiv's
   service layer).
5. **Panel** immediately calls `POST /tasks/{id}/run`.
6. **Search.** The backend reads CS 354's sections from `fixtures/courses/catalog.json`. The file
   is in the same shape as the real UW API that Rohan documented.
7. **Rank** (`app/courses/ranking.py`): open sections first, then fit to the request and the
   student's saved preferences (morning/evening, avoid Fridays). If Jev is configured, it scores
   fit too and the two are averaged. Each card lists its reasons ("Open: 30 seats").
8. **Split.** Because the student said "open", full sections are tagged `alternative`. The panel
   shows them under a separate heading with a **Watch** button instead of as results.
9. The task becomes `done`, and the panel renders the cards.

### 4.2 "Watch CS 577 lecture 001 for an open seat" → one alert

1. Same chat steps. Extraction reads `lecture 001` as section `LEC 001`, and the kind is
   `watch`.
2. `run` creates a **watch** row for exactly that section, and the task becomes `watching`.
   The watch lives in the database, so it survives closing the browser.
3. The **seat watcher** loop (`app/watchers/seats.py`) re-checks it every
   `WATCH_POLL_SECONDS`.
4. When seats go from 0 to more than 0, it records **one** alert and marks the watch `triggered`.
5. The **background worker** polls `GET /alerts?pending=true` every minute, shows a Chrome
   notification, and acks the alert so it never shows twice.
6. In the demo, `POST /dev/fixtures/seats` plays the role of "UW's data changed".

### 4.3 "Book my CS 354 midterm 1 … Dec 3 after 2pm" → verified reservation

This is the most involved flow, because it touches a web page and must never book without
permission.

1. Chat and extract give `{course: "CS 354", exam: "Midterm 1", earliest: Dec 3 2:00 PM}`, and
   the task is `ready`.
2. `run` moves the task to `searching` and replies with an **adapter request**: "open
   `/fixtures/prairietest/exam-slots.html` and read it."
3. **Panel → background → content script:**
   - The background opens the fixture tab and waits for it to load (`lib/tabs.ts`).
   - It asks the content script to read the page.
   - The content script returns every slot: time, room, seats.
4. **Panel** posts those slots to `POST /tasks/{id}/adapter-result`. The backend drops wrong
   courses, times before 2 PM and full sessions, ranks the rest, and the task becomes
   `candidates`.
5. The student clicks a card, `POST /select` moves the task to `awaiting_confirm`, and the
   **confirm dialog** opens.
6. The student clicks **Confirm**, `POST /confirm` runs, and the backend returns a **confirm
   token**: a one-time ticket good only for this student, this task and this exact slot, for
   5 minutes.
7. **The safety step.**
   - The panel sends the token to the content script.
   - Before clicking *Reserve*, the content script asks the backend (through the background) to
     **spend** the token: `POST /commit`.
   - The backend checks the token and marks it used. In the same database transaction, it moves
     the task to `executing`.
   - Only if that succeeds does the content script click.
8. The fixture page shows "Reservation confirmed, PTF-12031430". The content script reads it, and
   the panel posts it to `POST /booking-result`.
9. **Verify.** The backend checks that the confirmation matches the slot the student confirmed:
   course, exam, start time.
   - Match: `done`, a reservation row and an `.ics` calendar file.
   - Mismatch: `handed_off` ("check the exam site yourself").
   - Failure: `failed`.

### 4.4 UHS and tickets

`run` doesn't pretend. It moves the task straight to `handed_off` and returns the official next
step:

- UHS: MyUHS, or call 608-265-5600.
- Tickets: the official Badgers channels; Jev never buys tickets.

The panel shows this as a "Your next step" card.

---

## 5. The key ideas, and why they're built this way

**Tasks and the state machine.**

- Every request is a row whose status can only move along allowed edges, and every move writes an
  event row.
- Each task carries a `version`. The panel sends it with every action, and a stale one gets a 409
  instead of overwriting someone else's change.
- *Why:* booking flows have many steps and can be interrupted. The database always knows exactly
  where each request stands.

**"Jev advises, code decides."**

- Jev picks the module, scores fit, and gives a second opinion on whether a booking succeeded.
- It can never authorize a booking. Only a spent confirm token can (see the next point).
- *Why:* models can be wrong, but a wrong booking is costly. Hard rules live in code.

**The confirm token** (`app/services/actions.py`).

- The only way into `executing` is `POST /commit`, and it requires a token that is:
  - created by the student's click;
  - tied to one user, one task and one option;
  - single-use, expiring after 300 s, and stored only as a hash.
- Wrong, reused or expired tokens all get the same 403 and change nothing.
- The state machine itself refuses that move from anywhere else.
- *Why:* it's the plan's hard rule that every commit needs explicit confirmation, and no model
  can override it.

**Deduplicated alerts.**

- Each opening gets a sequence number. A conditional database update claims it, and a unique
  constraint `(watch_id, open_seq)` backs that up.
- *Why:* two checks running at once, or a retry, must not send two alerts for the same seat.

**Offline mode.**

- No keys means rule-based reading and decisions plus fixture data.
- With a Jev key (`OPENROUTER_API_KEY`), the configured Jev decider takes over the decisions.
- `GET /status` shows which mode is active.
- *Why:* anyone can run and test the whole demo for free, with identical results each time.

**Fixtures instead of live sites.**

- The fixture catalog keeps the real API's JSON shape. The fixture exam page is clearly labeled
  synthetic.
- The CBTF content script is allowed to run only on that local page.
- *Why:* there's no permission to touch the live systems yet, and this keeps the code ready to
  point at real data later.

**Login and access.**

- Locally there's a built-in `dev-user`.
- Anywhere else, requests need a bearer token from `scripts/create_token.py`, and only its hash
  is stored.
- The panel's Settings holds the backend URL and token.

---

## 6. Code map

| Path | What's there | Built by |
| --- | --- | --- |
| `extension/entrypoints/sidepanel/` | Chat UI, cards, confirm dialog, Watches, Settings | Arya; live flow added in integration |
| `extension/entrypoints/background.ts` | Runs adapters in tabs, forwards commit requests, notifications | integration |
| `extension/entrypoints/prairietest.content.ts`, `lib/adapters/` | Reads and clicks the saved CBTF page | integration (P6 scope) |
| `extension/lib/harness/` | Page snapshot + redaction, commit and password guards, step budget | integration (P6 scope) |
| `backend/app/domain/`, `app/services/tasks.py`, `app/db/` | Task statuses, legal moves, tables | Krishiv; extended in integration |
| `backend/app/agent/orchestrator/` | Message → parameters, follow-ups, replies | Jeffrey |
| `backend/app/agent/jev/` | `decide()`, questions, thresholds, OpenRouter client | Ari, nav k |
| `backend/app/agent/offline.py` | No-key extraction and decisions | integration |
| `backend/app/courses/` | Fixture course source, parser, ranking | integration (on Rohan's API notes) |
| `backend/app/watchers/` | Seat watches, alerts | integration (P3 scope) |
| `backend/app/services/actions.py`, `app/api/actions.py` | run / select / confirm / commit / verify | integration |
| `backend/migrations/versions/` | `0001` tasks (Krishiv), `0002` everything new | |
| `services/watch-service/` | Java live poller (future) | Rohan |
| `fixtures/` | Fake course catalog, saved exam pages | integration |
| `evals/` | Labeled test sets and harness | Ari, nav k |

---

## 7. Bugs found while testing in Chrome

| What happened | Why | Fix |
| --- | --- | --- |
| "Open sections" showed a closed section as a result | Ranking ignored "open" | `open_only` flag; open sections first; closed ones listed separately |
| "Watch … lecture 001" watched the whole course | "lecture 001" wasn't understood as a section | Section words normalized; a named section is never widened |
| Panel opened as a tab got "background did not respond" | Background rejected anything from a tab | Accept the extension's own pages, reject web pages |
| Exam tab "took too long to load" in headless Chrome | The page finished loading before we started listening | Listen first, then check (`lib/tabs.ts`) |

**Verified:**

- 303 backend tests on SQLite and PostgreSQL 15.
- 29 extension tests.
- A 23-step scripted walkthrough (`backend/scripts/demo_walkthrough.py`).
- nav k's manual run of the installed extension with live Jev: course search, CBTF booking
  (PTF-12031430) and a seat alert.

---

## 8. What isn't real yet, and why

- **Live course data:** UW's servers block requests from our backend, and we're waiting on UW IT
  (DoIT) permission. A next step could read course search from inside the browser instead.
  Enrolling would also need a logged-in "cart" adapter behind the same confirm token.
- **Real CBTF, MyUHS, ticket listings:** not built. UW's CBTF system isn't even confirmed.
- **Email alerts, calendar sync:** not built. `.ics` download works.
- **Jev outage:** if Jev is configured but down, the fallback is unsure about routing, so the
  student is asked to pick a module.

---

## 9. Glossary

| Term | Meaning |
| --- | --- |
| Adapter | Code that knows how to read and act on one website (here: the CBTF fixture page) |
| Candidate | One option found for a task (a section, an exam slot), with a fit score |
| Commit | Any action that creates, changes, cancels or pays for something; needs a confirm token |
| Confirm token | One-time ticket from the student's Confirm click, good for one option for 5 minutes |
| Content script | Extension code injected into a web page so it can read and click it |
| Fixture | Saved or synthetic copy of real data or pages, used instead of live systems |
| Handoff | The assistant stops and tells the student the official next step |
| Jev | Decision model that answers bounded questions with probabilities |
| MV3 | Manifest V3, Chrome's current extension format |
| Offline mode | No API keys: rules replace Claude and Jev; same answers every run |
| Task | One student request stored in the database, with a status and version |
| Watch | A saved instruction to alert the student when a section has an open seat |
