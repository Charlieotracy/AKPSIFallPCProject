"""Migration round trip on its own temporary SQLite file (Goal 2).

Plain `def` tests: migrations/env.py calls asyncio.run(), which can't run inside pytest's loop.
CHECK constraints are verified here and by the raw-insert tests, because `alembic check`
doesn't compare them.
"""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

ALEMBIC_INI = Path(__file__).resolve().parents[1] / "alembic.ini"

EXPECTED = {
    "tasks": {
        "pk": "pk_tasks",
        "checks": {
            "ck_tasks_module",
            "ck_tasks_kind",
            "ck_tasks_status",
            "ck_tasks_no_ticket_booking",
        },
        "indexes": {"ix_tasks_user_id_created_at"},
        "fks": set(),
    },
    "task_events": {
        "pk": "pk_task_events",
        "checks": {
            "ck_task_events_from_status",
            "ck_task_events_to_status",
            "ck_task_events_reason_code",
        },
        "indexes": set(),
        "fks": {"fk_task_events_task_id_tasks"},
    },
    "candidates": {
        "pk": "pk_candidates",
        "checks": set(),
        "indexes": {"ix_candidates_task_id_rank"},
        "fks": {"fk_candidates_task_id_tasks"},
    },
    "confirm_tokens": {
        "pk": "pk_confirm_tokens",
        "checks": set(),
        "indexes": {"ix_confirm_tokens_task_id"},
        "fks": {"fk_confirm_tokens_task_id_tasks", "fk_confirm_tokens_candidate_id_candidates"},
    },
    "reservations": {
        "pk": "pk_reservations",
        "checks": set(),
        "indexes": set(),
        "fks": {"fk_reservations_task_id_tasks", "fk_reservations_candidate_id_candidates"},
    },
    "watches": {
        "pk": "pk_watches",
        "checks": {"ck_watches_status"},
        "indexes": {"ix_watches_user_id_created_at", "ix_watches_status_next_check_at"},
        "fks": {"fk_watches_task_id_tasks"},
    },
    "alerts": {
        "pk": "pk_alerts",
        "checks": set(),
        "indexes": {"ix_alerts_user_id_created_at"},
        "fks": {"fk_alerts_watch_id_watches"},
    },
    "user_preferences": {
        "pk": "pk_user_preferences",
        "checks": {
            "ck_user_preferences_preferred_time",
            "ck_user_preferences_notification_channel",
            "ck_user_preferences_course_term",
        },
        "indexes": set(),
        "fks": set(),
    },
    "api_tokens": {"pk": "pk_api_tokens", "checks": set(), "indexes": set(), "fks": set()},
}


def _config(db_path: Path) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.attributes["database_url"] = f"sqlite+aiosqlite:///{db_path}"
    return cfg


def test_upgrade_downgrade_upgrade(tmp_path):
    db_path = tmp_path / "m.db"
    cfg = _config(db_path)
    sync_engine = create_engine(f"sqlite:///{db_path}")
    try:
        command.upgrade(cfg, "head")
        inspector = inspect(sync_engine)
        assert set(EXPECTED) <= set(inspector.get_table_names())
        for table, expected in EXPECTED.items():
            assert inspector.get_pk_constraint(table)["name"] == expected["pk"]
            assert {c["name"] for c in inspector.get_check_constraints(table)} == expected["checks"]
            assert {i["name"] for i in inspector.get_indexes(table)} == expected["indexes"]
            assert {f["name"] for f in inspector.get_foreign_keys(table)} == expected["fks"]

        command.downgrade(cfg, "base")
        remaining = set(inspect(sync_engine).get_table_names())
        assert not (set(EXPECTED) & remaining)

        command.upgrade(cfg, "head")
        assert set(EXPECTED) <= set(inspect(sync_engine).get_table_names())
    finally:
        sync_engine.dispose()


def test_0002_downgrade_restores_the_old_reason_constraint(tmp_path):
    """Down to 0001 and back: the reason-code CHECK is replaced both ways on SQLite."""
    from sqlalchemy import text

    db_path = tmp_path / "r.db"
    cfg = _config(db_path)
    sync_engine = create_engine(f"sqlite:///{db_path}")
    try:
        command.upgrade(cfg, "head")
        command.downgrade(cfg, "0001")
        with sync_engine.connect() as conn:
            sql = conn.execute(
                text("SELECT sql FROM sqlite_master WHERE name = 'task_events'")
            ).scalar_one()
        assert "seat_opened" not in sql and "internal_error" in sql
        command.upgrade(cfg, "head")
        with sync_engine.connect() as conn:
            sql = conn.execute(
                text("SELECT sql FROM sqlite_master WHERE name = 'task_events'")
            ).scalar_one()
        assert "seat_opened" in sql
    finally:
        sync_engine.dispose()
