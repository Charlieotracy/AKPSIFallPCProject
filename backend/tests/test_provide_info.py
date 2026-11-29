"""provide_info(): a follow-up answer updates a needs_info task's params and maybe its status."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.db.models import TaskEventRow, TaskRow
from app.domain.errors import IllegalTransition, InvalidTaskParams, TaskNotFound, VersionConflict
from app.services.tasks import provide_info


async def _provide(sessionmaker, task, *, params, complete, version=None, user_id="dev-user"):
    async with sessionmaker() as session, session.begin():
        return await provide_info(
            session,
            user_id=user_id,
            task_id=task.id,
            expected_version=task.version if version is None else version,
            params=params,
            complete=complete,
        )


async def _state(sessionmaker, task_id):
    async with sessionmaker() as s:
        row = await s.get(TaskRow, task_id)
        events = (
            await s.execute(
                select(TaskEventRow)
                .where(TaskEventRow.task_id == task_id)
                .order_by(TaskEventRow.version)
            )
        ).scalars()
        return row, [(e.version, e.from_status, e.to_status, e.reason_code) for e in events]


async def test_complete_answer_moves_to_ready(make_task, sessionmaker):
    task = await make_task(
        module="cbtf", kind="book", params={"exam": "Midterm"}, initial_status="needs_info"
    )

    updated = await _provide(
        sessionmaker, task, params={"course": "CS 354", "exam": "Midterm"}, complete=True
    )

    assert (updated.status, updated.version) == ("ready", 2)
    row, events = await _state(sessionmaker, task.id)
    assert row.params == {"course": "CS 354", "exam": "Midterm"}
    assert events == [
        (1, None, "needs_info", "created"),
        (2, "needs_info", "ready", "info_provided"),
    ]


async def test_partial_answer_saves_params_and_stays_in_needs_info(make_task, sessionmaker):
    task = await make_task(module="tickets", kind="watch", params={}, initial_status="needs_info")

    updated = await _provide(sessionmaker, task, params={"sport": "football"}, complete=False)

    assert (updated.status, updated.version) == ("needs_info", 2)
    row, events = await _state(sessionmaker, task.id)
    assert row.params == {"sport": "football"}
    assert events[-1] == (2, "needs_info", "needs_info", "missing_info")
    assert len(events) == row.version  # every version still has exactly one event


async def test_stale_version_changes_nothing(make_task, sessionmaker):
    task = await make_task(params={}, initial_status="needs_info")
    with pytest.raises(VersionConflict):
        await _provide(sessionmaker, task, params={"course": "CS 354"}, complete=True, version=5)
    row, events = await _state(sessionmaker, task.id)
    assert (row.status, row.version, row.params, len(events)) == ("needs_info", 1, {}, 1)


async def test_only_needs_info_tasks_take_more_info(make_task, sessionmaker):
    task = await make_task(params={"course": "CS 354"}, initial_status="ready")
    with pytest.raises(IllegalTransition):
        await _provide(sessionmaker, task, params={"course": "CS 400"}, complete=True)


async def test_params_go_through_the_creation_rules(make_task, sessionmaker):
    task = await make_task(module="uhs", kind="book", params={}, initial_status="needs_info")
    with pytest.raises(InvalidTaskParams):
        await _provide(
            sessionmaker, task, params={"category": "other", "reason": "x"}, complete=True
        )


async def test_another_users_task_is_not_found(make_task, sessionmaker):
    task = await make_task(user_id="other-user", params={}, initial_status="needs_info")
    with pytest.raises(TaskNotFound):
        await _provide(sessionmaker, task, params={"course": "CS 354"}, complete=True)
