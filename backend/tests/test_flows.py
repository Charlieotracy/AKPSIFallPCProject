"""End-to-end HTTP flows in offline mode (no keys): chat -> run -> cards -> watch/confirm.

Every request goes through the real app: OfflineLLM extraction, OfflineDecider routing, the
fixture course catalog and the saved CBTF page (read by tests/fixture_pages.py).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update

from app.db.models import AlertRow, ConfirmTokenRow, TaskEventRow
from tests.fixture_pages import confirmation_for, exam_slots

CBTF_PROMPT = "Book my CS 354 midterm 1 at the CBTF on Dec 3, 2026 after 2pm"


async def chat(client, message: str, **extra) -> dict:
    response = await client.post("/chat", json={"message": message, **extra})
    assert response.status_code == 200, response.text
    return response.json()


async def run(client, task: dict) -> dict:
    response = await client.post(
        f"/tasks/{task['id']}/run", json={"expected_version": task["version"]}
    )
    assert response.status_code == 200, response.text
    return response.json()


async def chat_and_run(client, message: str) -> dict:
    body = await chat(client, message)
    assert body["outcome"] == "task", body
    assert body["task"]["status"] == "ready", body
    return await run(client, body["task"])


async def reasons(sessionmaker, task_id: str) -> list[str]:
    async with sessionmaker() as s:
        rows = await s.execute(
            select(TaskEventRow.reason_code)
            .where(TaskEventRow.task_id == uuid.UUID(task_id))
            .order_by(TaskEventRow.version)
        )
        return list(rows.scalars())


# --- courses search and ranking -----------------------------------------------------------


async def test_course_search_returns_ranked_fixture_cards(client, sessionmaker):
    result = await chat_and_run(client, "Find sections of CS 577")
    assert result["task"]["status"] == "done"
    cards = result["candidates"]
    assert [c["rank"] for c in cards] == [1, 2, 3]
    # Availability first: the only open section (LEC 002) leads.
    assert cards[0]["data"]["sections"] == ["LEC 002"]
    assert cards[0]["data"]["status"] == "OPEN"
    assert all(c["data"]["source"] == "fixture" for c in cards)
    assert "offline fixture data" in result["reply"]
    assert await reasons(sessionmaker, result["task"]["id"]) == [
        "created",
        "search_started",
        "results_ready",
    ]


async def test_open_sections_prompt_never_returns_a_closed_section_as_a_result(client):
    # Literal demo prompt (regression: closed LEC 003 used to come back as a result).
    result = await chat_and_run(client, "Find open sections of CS 354")
    assert result["task"]["params"]["open_only"] is True
    results = [c for c in result["candidates"] if c["data"]["group"] == "result"]
    alternatives = [c for c in result["candidates"] if c["data"]["group"] == "alternative"]
    assert {tuple(c["data"]["sections"]) for c in results} == {("LEC 001",), ("LEC 002",)}
    assert all(c["data"]["status"] == "OPEN" for c in results)
    assert [c["data"]["sections"] for c in alternatives] == [["LEC 003"]]
    assert alternatives[0]["data"]["watchable"] is True
    # Alternatives rank after every result, and the reply says they're separate.
    assert max(c["rank"] for c in results) < min(c["rank"] for c in alternatives)
    assert "Found 2 open sections" in result["reply"]
    assert "1 full section is listed separately" in result["reply"]


async def test_open_only_with_nothing_open_says_so(client):
    result = await chat_and_run(client, "Find open sections of CS 400")
    assert all(c["data"]["group"] == "alternative" for c in result["candidates"])
    assert result["reply"].startswith("No open sections of COMP SCI 400 right now")


async def test_preferences_change_the_ranking(client):
    first = await chat_and_run(client, "Find sections of MATH 222")
    assert first["candidates"][0]["data"]["sections"] == ["LEC 002", "DIS 321"]  # most seats

    put = await client.put(
        "/preferences",
        json={
            "preferred_time": "evening",
            "notification_channel": "browser",
            "avoid_fridays": False,
        },
    )
    assert put.status_code == 200
    evening = await chat_and_run(client, "Find sections of MATH 222")
    best = evening["candidates"][0]
    assert best["data"]["sections"] == ["LEC 003", "DIS 341"]
    assert "Partly in the evening" in best["data"]["reasons"]  # lecture 5:30 PM, DIS 3:30 PM
    assert best["fit"] > evening["candidates"][1]["fit"]


async def test_avoid_fridays_preference(client):
    await client.put("/preferences", json={"avoid_fridays": True})
    result = await chat_and_run(client, "Find open sections of CS 354")
    assert result["candidates"][0]["data"]["sections"] == ["LEC 002"]  # TR, not MWF


async def test_unknown_course_and_other_term(client):
    missing = await chat_and_run(client, "Find sections of CS 999")
    assert missing["candidates"] == []
    assert "couldn't find CS 999" in missing["reply"]
    other = await chat_and_run(client, "Find sections of CS 577 for Fall 2030")
    assert "only covers Spring 2027" in other["reply"]


async def test_course_book_select_hands_off_to_enroll(client, sessionmaker):
    result = await chat_and_run(client, "Enroll me in CS 577")
    assert result["task"]["status"] == "candidates"
    task, card = result["task"], result["candidates"][0]
    selected = await client.post(
        f"/tasks/{task['id']}/select",
        json={"expected_version": task["version"], "candidate_id": card["id"]},
    )
    body = selected.json()
    assert body["task"]["status"] == "handed_off"
    assert body["handoff"]["url"] == "https://enroll.wisc.edu/"
    assert str(card["data"]["class_number"]) in body["handoff"]["message"]


# --- watches and alerts -----------------------------------------------------------------


async def set_seats(client, card_or_watch_data: dict, seats: int) -> None:
    response = await client.post(
        "/dev/fixtures/seats",
        json={
            "term_code": card_or_watch_data["term_code"],
            "class_number": card_or_watch_data["class_number"],
            "open_seats": seats,
        },
    )
    assert response.status_code == 200, response.text


async def alerts(client) -> list[dict]:
    return (await client.get("/alerts")).json()


async def check(client, watch_id: str) -> dict:
    response = await client.post(f"/watches/{watch_id}/check")
    assert response.status_code == 200, response.text
    return response.json()


async def test_watch_from_card_alerts_once_per_opening(client):
    search = await chat_and_run(client, "Find sections of CS 400")
    card = search["candidates"][0]
    assert card["data"]["watchable"] is True

    created = await client.post("/watches", json={"candidate_id": card["id"]})
    assert created.status_code == 201
    watch = created.json()
    again = await client.post("/watches", json={"candidate_id": card["id"]})
    assert again.status_code == 200 and again.json()["id"] == watch["id"]  # no duplicate watch

    assert (await check(client, watch["id"]))["status"] == "active"
    assert await alerts(client) == []

    await set_seats(client, card["data"], 3)
    after = await check(client, watch["id"])
    assert after["status"] == "triggered" and after["open_seq"] == 1
    first = await alerts(client)
    assert len(first) == 1 and "Seat open" in first[0]["title"]

    # Repeat checks while it stays open, and after resuming, never re-alert.
    await check(client, watch["id"])
    resumed = await client.patch(f"/watches/{watch['id']}", json={"active": True})
    assert resumed.json()["status"] == "active"
    await check(client, watch["id"])
    assert len(await alerts(client)) == 1

    # Closes, then reopens: exactly one new alert.
    await set_seats(client, card["data"], 0)
    await check(client, watch["id"])
    await set_seats(client, card["data"], 1)
    assert (await check(client, watch["id"]))["open_seq"] == 2
    assert len(await alerts(client)) == 2


async def test_watch_prompt_scopes_to_the_named_lecture(client, sessionmaker):
    # Literal demo prompt (regression: it used to watch all of CS 577; LEC 002 is open).
    result = await chat_and_run(client, "Watch CS 577 lecture 001 for an open seat")
    assert result["task"]["params"]["section"] == "LEC 001"
    assert result["task"]["status"] == "watching"
    watch = result["watch"]
    assert watch["title"] == "COMP SCI 577 LEC 001"
    assert watch["class_number"] is not None
    assert watch["last_open_seats"] == 0
    assert "Heads up" not in result["reply"]  # LEC 002's open seats don't count

    # Opening LEC 001 alerts and finishes the watch task.
    await set_seats(
        client, {"term_code": watch["term_code"], "class_number": watch["class_number"]}, 2
    )
    await check(client, watch["id"])
    assert len(await alerts(client)) == 1
    task = (await client.get(f"/tasks/{result['task']['id']}")).json()
    assert task["status"] == "done"
    assert (await reasons(sessionmaker, task["id"]))[-1] == "seat_opened"


async def test_watch_for_a_missing_section_fails_instead_of_widening(client):
    result = await chat_and_run(client, "Watch CS 577 lecture 009 for an open seat")
    assert result["task"]["status"] == "failed"
    assert result["watch"] is None
    assert "has no LEC 009" in result["reply"]
    assert (await client.get("/watches")).json() == []


async def test_discussion_word_scopes_search(client):
    result = await chat_and_run(client, "Find MATH 222 discussion 341")
    assert [c["data"]["sections"] for c in result["candidates"]] == [["LEC 003", "DIS 341"]]


async def test_background_checker_and_dedupe_under_a_race(client, sessionmaker):
    from app.courses.source import FixtureCourseSource
    from app.db.models import WatchRow
    from app.watchers.seats import check_due_watches, check_watch

    result = await chat_and_run(client, "Watch CS 400 and tell me when a seat opens")
    watch = result["watch"]
    source = FixtureCourseSource()
    source.set_open_seats("1274", 40119, 5)  # CS 400 LEC 001 in the fixture catalog

    # Two workers that both loaded the watch before either wrote: only one alert.
    async with sessionmaker() as a, sessionmaker() as b:
        wa = await a.get(WatchRow, uuid.UUID(watch["id"]))
        wb = await b.get(WatchRow, uuid.UUID(watch["id"]))
        async with a.begin_nested():
            assert await check_watch(a, source, wa) is not None
        await a.commit()
        async with b.begin_nested():
            assert await check_watch(b, source, wb) is None
        await b.commit()
    async with sessionmaker() as s:
        assert len(list((await s.execute(select(AlertRow))).scalars())) == 1

    # The due-checker skips triggered watches entirely.
    later = datetime.now(UTC) + timedelta(hours=1)
    assert await check_due_watches(sessionmaker, source, now=later) == 0


async def test_alert_ack_and_watch_delete(client):
    search = await chat_and_run(client, "Find sections of CS 400")
    card = search["candidates"][0]
    watch = (await client.post("/watches", json={"candidate_id": card["id"]})).json()
    await set_seats(client, card["data"], 4)
    await check(client, watch["id"])
    pending = (await client.get("/alerts?pending=true")).json()
    assert len(pending) == 1
    acked = await client.post(f"/alerts/{pending[0]['id']}/ack")
    assert acked.json()["delivered_at"] is not None
    assert (await client.get("/alerts?pending=true")).json() == []
    paused = await client.patch(f"/watches/{watch['id']}", json={"active": False})
    assert paused.json()["status"] == "paused"
    assert (await client.delete(f"/watches/{watch['id']}")).status_code == 204
    assert (await client.get("/watches")).json() == []
    assert (await client.delete(f"/watches/{watch['id']}")).status_code == 404


# --- CBTF on the saved fixture page --------------------------------------------------------


async def cbtf_candidates(client) -> tuple[dict, list[dict]]:
    started = await chat_and_run(client, CBTF_PROMPT)
    assert started["task"]["status"] == "searching"
    assert started["adapter"] == {
        "site": "prairietest_fixture",
        "op": "search",
        "path": "/fixtures/prairietest/exam-slots.html",
    }
    task = started["task"]
    response = await client.post(
        f"/tasks/{task['id']}/adapter-result",
        json={
            "expected_version": task["version"],
            "page_state": "expected_page",
            "candidates": exam_slots(),
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    return body["task"], body["candidates"]


async def select_and_confirm(client, task: dict, card: dict) -> tuple[dict, str]:
    selected = (
        await client.post(
            f"/tasks/{task['id']}/select",
            json={"expected_version": task["version"], "candidate_id": card["id"]},
        )
    ).json()
    task = selected["task"]
    assert task["status"] == "awaiting_confirm"
    confirmed = await client.post(
        f"/tasks/{task['id']}/confirm",
        json={"expected_version": task["version"], "candidate_id": card["id"], "confirmed": True},
    )
    assert confirmed.status_code == 200, confirmed.text
    return task, confirmed.json()["confirm_token"]


async def commit(client, task: dict, card: dict, token: str):
    return await client.post(
        f"/tasks/{task['id']}/commit", json={"candidate_id": card["id"], "confirm_token": token}
    )


def slot_for(card: dict) -> dict:
    return next(s for s in exam_slots() if s["external_id"] == card["data"]["slot_id"])


async def test_cbtf_fixture_booking_end_to_end(client, sessionmaker):
    task, cards = await cbtf_candidates(client)
    # Only CS 354 Midterm 1, Dec 3 at or after 2 PM, and not the full 7 PM session.
    assert task["status"] == "candidates"
    assert {c["data"]["slot_id"] for c in cards} == {
        "cs354-m1-20261203-1430",
        "cs354-m1-20261203-1700",
    }
    card = cards[0]
    task, token = await select_and_confirm(client, task, card)
    committed = await commit(client, task, card, token)
    assert committed.status_code == 200
    task = committed.json()["task"]
    assert task["status"] == "executing"

    done = await client.post(
        f"/tasks/{task['id']}/booking-result",
        json={
            "candidate_id": card["id"],
            "outcome": "confirmed",
            "confirmation": confirmation_for(slot_for(card)),
            "page_text": "Reservation confirmed. Confirmation number PTF-12031430",
        },
    )
    body = done.json()
    assert body["task"]["status"] == "done"
    assert (
        body["reservation"]["confirmation_code"]
        == confirmation_for(slot_for(card))["confirmation_code"]
    )
    assert body["task"]["outcome"]["verified"] is True
    assert "not a real reservation" in body["reply"]
    ics = await client.get(body["reservation"]["ics_path"])
    assert ics.headers["content-type"].startswith("text/calendar")
    assert "SUMMARY:CS 354 Midterm 1 (CBTF)" in ics.text
    assert await reasons(sessionmaker, task["id"]) == [
        "created",
        "search_started",
        "candidates_ready",
        "candidate_selected",
        "commit_authorized",
        "booking_succeeded",
    ]


async def test_commit_without_confirmation_is_refused(client):
    task, cards = await cbtf_candidates(client)
    selected = (
        await client.post(
            f"/tasks/{task['id']}/select",
            json={"expected_version": task["version"], "candidate_id": cards[0]["id"]},
        )
    ).json()
    response = await commit(client, selected["task"], cards[0], "x" * 43)
    assert response.status_code == 403
    after = (await client.get(f"/tasks/{task['id']}")).json()
    assert after["status"] == "awaiting_confirm"


async def test_token_is_bound_to_the_candidate(client):
    task, cards = await cbtf_candidates(client)
    task, token = await select_and_confirm(client, task, cards[0])
    assert (await commit(client, task, cards[1], token)).status_code == 403
    assert (await commit(client, task, cards[0], token)).status_code == 200


async def test_token_is_single_use(client, sessionmaker):
    task, cards = await cbtf_candidates(client)
    task, token = await select_and_confirm(client, task, cards[0])
    assert (await commit(client, task, cards[0], token)).status_code == 200
    assert (await commit(client, task, cards[0], token)).status_code == 403
    async with sessionmaker() as s:
        used = (await s.execute(select(ConfirmTokenRow.used_at))).scalars().all()
    assert len(used) == 1 and used[0] is not None


async def test_expired_token_is_refused(client, sessionmaker):
    task, cards = await cbtf_candidates(client)
    task, token = await select_and_confirm(client, task, cards[0])
    async with sessionmaker() as s, s.begin():
        await s.execute(
            update(ConfirmTokenRow).values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
    assert (await commit(client, task, cards[0], token)).status_code == 403


async def test_reconfirm_and_unselect_revoke_earlier_tokens(client):
    task, cards = await cbtf_candidates(client)
    task, old = await select_and_confirm(client, task, cards[0])
    again = await client.post(
        f"/tasks/{task['id']}/confirm",
        json={
            "expected_version": task["version"],
            "candidate_id": cards[0]["id"],
            "confirmed": True,
        },
    )
    new = again.json()["confirm_token"]
    assert (await commit(client, task, cards[0], old)).status_code == 403

    back = await client.post(
        f"/tasks/{task['id']}/unselect", json={"expected_version": task["version"]}
    )
    assert back.json()["task"]["status"] == "candidates"
    assert (await commit(client, back.json()["task"], cards[0], new)).status_code == 403


async def test_confirm_requires_the_selected_candidate_and_explicit_true(client):
    task, cards = await cbtf_candidates(client)
    selected = (
        await client.post(
            f"/tasks/{task['id']}/select",
            json={"expected_version": task["version"], "candidate_id": cards[0]["id"]},
        )
    ).json()["task"]
    wrong = await client.post(
        f"/tasks/{task['id']}/confirm",
        json={
            "expected_version": selected["version"],
            "candidate_id": cards[1]["id"],
            "confirmed": True,
        },
    )
    assert wrong.status_code == 403
    implicit = await client.post(
        f"/tasks/{task['id']}/confirm",
        json={
            "expected_version": selected["version"],
            "candidate_id": cards[0]["id"],
            "confirmed": False,
        },
    )
    assert implicit.status_code == 422


async def test_service_transition_cannot_skip_the_token(client, sessionmaker):
    from app.domain.errors import GuardedTransition
    from app.domain.tasks import ReasonCode, TaskStatus
    from app.services.tasks import transition

    task, cards = await cbtf_candidates(client)
    selected = (
        await client.post(
            f"/tasks/{task['id']}/select",
            json={"expected_version": task["version"], "candidate_id": cards[0]["id"]},
        )
    ).json()["task"]
    async with sessionmaker() as s, s.begin():
        with pytest.raises(GuardedTransition):
            await transition(
                s,
                user_id="dev-user",
                task_id=uuid.UUID(selected["id"]),
                expected_version=selected["version"],
                to_status=TaskStatus.EXECUTING,
                reason=ReasonCode.COMMIT_AUTHORIZED,
            )


async def test_mismatched_confirmation_is_handed_off(client):
    task, cards = await cbtf_candidates(client)
    task, token = await select_and_confirm(client, task, cards[0])
    task = (await commit(client, task, cards[0], token)).json()["task"]
    wrong = confirmation_for(slot_for(cards[1]))  # page shows a different session
    result = await client.post(
        f"/tasks/{task['id']}/booking-result",
        json={"candidate_id": cards[0]["id"], "outcome": "confirmed", "confirmation": wrong},
    )
    body = result.json()
    assert body["task"]["status"] == "handed_off"
    assert body["task"]["outcome"]["reason"] == "verification_failed"
    assert body["reservation"] is None


async def test_not_confirmed_result_fails_without_reservation(client):
    task, cards = await cbtf_candidates(client)
    task, token = await select_and_confirm(client, task, cards[0])
    task = (await commit(client, task, cards[0], token)).json()["task"]
    result = await client.post(
        f"/tasks/{task['id']}/booking-result",
        json={"candidate_id": cards[0]["id"], "outcome": "not_confirmed"},
    )
    assert result.json()["task"]["status"] == "failed"
    assert (await client.get(f"/tasks/{task['id']}/reservation.ics")).status_code == 404


async def test_login_required_then_resume(client):
    started = await chat_and_run(client, CBTF_PROMPT)
    task = started["task"]
    waiting = (
        await client.post(
            f"/tasks/{task['id']}/adapter-result",
            json={"expected_version": task["version"], "page_state": "login_required"},
        )
    ).json()
    assert waiting["task"]["status"] == "awaiting_login"
    assert "Never type your password" in waiting["reply"]
    resumed = (
        await client.post(
            f"/tasks/{task['id']}/resume", json={"expected_version": waiting["task"]["version"]}
        )
    ).json()
    assert resumed["task"]["status"] == "searching"
    assert resumed["adapter"]["op"] == "search"


async def test_stale_version_and_wrong_status_are_409(client):
    started = await chat_and_run(client, CBTF_PROMPT)
    task = started["task"]
    stale = await client.post(
        f"/tasks/{task['id']}/run", json={"expected_version": task["version"] - 1}
    )
    assert stale.status_code == 409
    rerun = await client.post(
        f"/tasks/{task['id']}/run", json={"expected_version": task["version"]}
    )
    assert rerun.status_code == 409


# --- honest handoffs ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("message", "reason", "needle"),
    [
        ("Book a UHS appointment for a flu shot", "uhs_not_automated", "608-265-5600"),
        ("Find 2 Badgers football tickets vs Ohio State", "tickets_never_bought", "never buys"),
        (
            "Watch for an open CBTF slot for my CS 354 midterm",
            "cbtf_watch_not_built",
            "isn't built",
        ),
    ],
)
async def test_unsupported_live_actions_hand_off(client, message, reason, needle):
    result = await chat_and_run(client, message)
    assert result["task"]["status"] == "handed_off"
    assert result["handoff"]["reason"] == reason
    assert needle in result["handoff"]["message"]
    assert result["task"]["outcome"]["type"] == "handoff"


async def test_fixture_page_is_served_locally(client):
    page = await client.get("/fixtures/prairietest/exam-slots.html")
    assert page.status_code == 200 and "SYNTHETIC SAVED FIXTURE" in page.text
    assert (await client.get("/fixtures/prairietest/../../README.md")).status_code == 404
