# Fixtures

Scrubbed or synthetic inputs for offline demos and tests. Nothing here is live UW data.

| Path | What | Used by |
| --- | --- | --- |
| `courses/catalog.json` | **Synthetic** Spring 2027 course catalog in the public enroll API `enrollmentPackages` shape (see `docs/course-api.md`). Meeting times are ms after local midnight by fixture convention. | Backend `FixtureCourseSource` (course search, ranking, seat watches) |
| `prairietest/exam-slots.html` | **Synthetic** saved exam-reservation page (CS 354 Midterm 1, CS 400 Exam 2, Dec 2–4 2026). A small inline script turns *Reserve* into a confirmation view. | Extension CBTF fixture adapter (vitest + browser e2e), served by a local backend at `/fixtures/prairietest/exam-slots.html` |
| `prairietest/signed-out.html` | **Synthetic** expired-session page with a password field | Login detection tests |

Real captures for the Java Watch Service live in `services/watch-service/src/test/resources/enroll/`.

The backend serves the PrairieTest pages only when `APP_ENV` is `local` or `test`. The
extension's CBTF content script matches only those local fixture URLs, never a live site.
