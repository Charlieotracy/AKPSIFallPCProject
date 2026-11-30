# Demo script

A repeatable local demo of the five deliverables. Everything runs on one machine against
fixture data: no UW site is contacted and nothing real is booked.

**What has been verified, and how**

| Check | Command | Result |
| --- | --- | --- |
| Backend tests (SQLite and local PostgreSQL 15; CI runs 16) | `cd backend && uv run pytest -q` | 303 passed, 1 skipped (live-Claude test) |
| Migrations up/down/up and `alembic check` (SQLite and local PostgreSQL 15) | see `backend/README.md` | pass |
| Extension typecheck, unit tests, build | `cd extension && npm run compile && npm test && npm run build` | 29 tests pass; build in `extension/.output/chrome-mv3` |
| HTTP walkthrough of this whole script | `cd backend && uv run python scripts/demo_walkthrough.py --base-url http://127.0.0.1:8000` | 23 checks PASS (offline mode, fresh DB) |
| Background watcher alerts without a manual check | section 2, step 5 | alert after 33 s with `WATCH_POLL_SECONDS=15` |
| Installed Chrome side panel against a local backend with live Jev (integrator QA) | sections 2–3 by hand | passed: chat/course flows; CBTF search, Go back, Confirm, fixture page showed PTF-12031430, backend verified `done`; literal watch prompt scoped to LEC 001, seats set on 40017, Check now → one "Seat open: COMP SCI 577 LEC 001" alert, watch "Seat opened" |

The panel steps below drive the same API as `demo_walkthrough.py`. The CBTF adapter's page
logic (read slots, refuse to click without backend authorization, read the confirmation,
redact the student) is also covered by `extension/tests/prairietestFixture.test.ts` against the
same saved page. The temporary Chrome browser check also verified search, cancellation, and fixture confirmation after the tab-loader fix. Seat-alert display and deduplication were verified in the installed Chrome side panel.

## Setup (once)

1. From the repo root: `./scripts/start-demo.sh`. It installs, builds the extension, migrates
   the database to the latest revision (0002) and serves the backend on **port 8000**.
   The port matters: the CBTF content script only matches
   `http://127.0.0.1:8000/fixtures/prairietest/*` (and `localhost:8000`).
2. Chrome: `chrome://extensions` → Developer mode → **Load unpacked** →
   `extension/.output/chrome-mv3`. Pin **Jev UW** and click it to open the side panel.
   (For a projector, open `chrome-extension://<id>/sidepanel.html` in a tab; it works the same.)
3. The header should read **Live** and "Connected · offline rules" (or "Jev decisions" when
   Jev credentials are configured on the backend). Settings → Backend connection → Save and
   test shows the modes. No token is needed for the local dev user.
4. Optional reset between runs: `curl -X POST localhost:8000/dev/fixtures/reset` (seat counts),
   or stop the backend, delete `backend/jev_uw_local.db` and start again (all tasks/watches).

Offline mode is the default: with no keys the answers below are deterministic. With
`OPENROUTER_API_KEY` set, routing, readiness, ranking blend and booking verification call Jev;
wording is the same, and the ranking *within* open results can differ (cards then say
"Preference fit (rules + Jev)").

## 1. Backend connected to the side panel

Show the header (**Live**, connected) and Settings → Backend connection → **Save and test**:
"Connected as dev-user", extraction/decisions modes, "Courses: fixture catalog · fixtures on".

## 2. Courses: chat → fixture search → preference-ranked cards → watch → one alert

1. Click quick action **Find a course** (fills `Find open sections of CS 354`) → Send.
   Expected reply: *"Found 2 open sections of COMP SCI 354 in the Spring 2027 catalog (offline
   fixture data), ranked by your preferences. Best match: COMP SCI 354 LEC 001 · Mon/Wed/Fri
   8:50 AM–9:40 AM, 30 open. 1 full section is listed separately…"*
   - **Suggested options:** LEC 001 (30 open), LEC 002 (4 open), each with fit bar and reasons.
   - **Full right now – watch for a seat:** LEC 003. A closed section is never shown as a result.
2. Settings → Preferred time **Evening** → Save. Back to Chat → New chat →
   `Find sections of MATH 222`. Expected best match: **MATH 222 LEC 003 + DIS 341 · Tue/Thu
   5:30 PM** ("Partly in the evening"), ahead of the 12:05 PM and 7:45 AM sections. Set the
   preference back to **Any time** afterwards.
3. New chat → quick action **Watch a section** (`Watch CS 577 lecture 001 for an open seat`).
   Expected: *"Watching COMP SCI 577 LEC 001 for an open seat. I'll alert you once when a seat
   opens (saved on the backend…)"*. It is scoped to LEC 001 even though LEC 002 is open.
4. Open a seat in the fixture (stands in for UW's data changing):
   ```
   curl -X POST localhost:8000/dev/fixtures/seats -H 'content-type: application/json' \
     -d '{"term_code": "1274", "class_number": 40017, "open_seats": 2}'
   ```
   (40017 is CS 577 LEC 001 in `fixtures/courses/catalog.json`.)
5. Watches tab → **Check now** on "COMP SCI 577 LEC 001" (or wait: the backend checks on its
   own every `WATCH_POLL_SECONDS`, default 60 s plus jitter). Expected: status **Seat opened**,
   one alert "Seat open: COMP SCI 577 LEC 001", and a Chrome notification (the background
   worker polls alerts every minute; Check now triggers it immediately).
6. Press **Resume** then **Check now** again: still exactly one alert (deduplicated per
   opening). Close and reopen the panel: the watch and alert are still there (persistent).
7. Alternative path: on a search, press **Watch for an open seat** on a full card.

## 3. CBTF reservation on the saved local fixture page, with enforced confirmation

1. New chat → quick action **Book an exam**
   (`Book my CS 354 midterm 1 at the CBTF on Dec 3, 2026 after 2pm`).
   Expected: the assistant opens a tab with the saved fixture page
   (`/fixtures/prairietest/exam-slots.html`, banner "Saved local fixture…"), reads 7 sessions,
   and shows **2 cards**: Thu Dec 3 2:30 PM (12 seats) and 5:00 PM (5 seats). Earlier sessions,
   the full 7 PM one and CS 400 are filtered out.
2. **Reserve this session** on 2:30 PM → the confirm dialog names the session and explains the
   one-time authorization. **Go back** returns to the cards (any token is revoked).
3. Select again → **Confirm**. The panel gets a single-use token; the content script asks the
   backend to consume it, and only then clicks *Reserve* on the fixture tab. The fixture shows
   "Reservation confirmed", PTF-12031430.
4. Expected panel result: **Reserved and verified (fixture)**, CS 354 Midterm 1 (CBTF), Thu Dec 3
   2:30 PM, CBTF Room 1240 CS, confirmation **PTF-12031430**, and **Add to calendar (.ics)**.
   The backend verified the page's course, exam and start time against the confirmed card.
5. Enforcement (show with curl, or point at the tests): a commit without a confirmed token, with
   another card's token, a reused token or an expired one returns **403** and nothing is clicked.
   `demo_walkthrough.py` step 5 shows the first two live.

The adapter runs only on this local fixture page. UW's CBTF system is unconfirmed, so there is
no live CBTF adapter.

## 4. Honest handoffs

- `Find a UHS appointment` → "Booking at UHS needs your own NetID sign-in, and this build
  doesn't automate MyUHS… call UHS at 608-265-5600", with a link to uhs.wisc.edu.
- `Find 2 Badgers football tickets vs Ohio State` → "Jev never buys tickets, and this build has
  no resale-listing feed…", with a link to the official UW Badgers site.
- `Enroll me in CS 577` → choose a section → "Add class number … to your cart in Course Search &
  Enroll and enroll yourself."
- `Watch for an open CBTF slot for my CS 354 midterm` → slot watching isn't built yet.

## Automated version

`cd backend && uv run python scripts/demo_walkthrough.py --base-url http://127.0.0.1:8000` performs steps 2–4 over HTTP, asserts each expected result and exits 1 on the first
mismatch. Run it against a fresh database for the exact output above; it leaves tasks and an
alert behind and resets fixture seats at the end.
