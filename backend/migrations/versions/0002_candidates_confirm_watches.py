"""Candidates, confirm tokens, reservations, watches, alerts, preferences, API tokens.

Also adds tasks.selected_candidate_id / tasks.outcome and four reason codes. Hand-written, with
literal value lists for the same reason as 0001.

Revision ID: 0002
Revises: 0001
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

from app.db.types import UTCDateTime

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON_TYPE = sa.JSON().with_variant(JSONB(), "postgresql")
OLD_REASONS = (
    "'created', 'info_provided', 'missing_info', 'search_started', 'login_required', "
    "'login_completed', 'results_ready', 'candidates_ready', 'candidate_selected', "
    "'candidate_changed', 'booking_succeeded', 'booking_failed', 'outcome_unknown', "
    "'not_bookable_online', 'watch_started', 'watch_ended', 'user_cancelled', 'internal_error'"
)
NEW_REASONS = OLD_REASONS + (
    ", 'no_results', 'commit_authorized', 'verification_failed', 'seat_opened'"
)


def _set_reasons(values: str) -> None:
    with op.batch_alter_table("task_events", recreate="auto") as batch:
        batch.drop_constraint(op.f("ck_task_events_reason_code"), type_="check")
        batch.create_check_constraint(
            op.f("ck_task_events_reason_code"), f"reason_code IN ({values})"
        )


def upgrade() -> None:
    with op.batch_alter_table("tasks") as batch:
        batch.add_column(sa.Column("selected_candidate_id", sa.Uuid(), nullable=True))
        batch.add_column(sa.Column("outcome", JSON_TYPE, nullable=True))
    _set_reasons(NEW_REASONS)

    op.create_table(
        "candidates",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.String(64), nullable=False),
        sa.Column("external_id", sa.String(128), nullable=False),
        sa.Column("label", sa.String(200), nullable=False),
        sa.Column("starts_at", UTCDateTime(), nullable=True),
        sa.Column("ends_at", UTCDateTime(), nullable=True),
        sa.Column("data", JSON_TYPE, nullable=False),
        sa.Column("fit", sa.Float(), nullable=False),
        sa.Column("rank", sa.Integer(), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_candidates")),
        sa.ForeignKeyConstraint(
            ["task_id"], ["tasks.id"], name=op.f("fk_candidates_task_id_tasks")
        ),
        sa.UniqueConstraint("task_id", "external_id", name=op.f("uq_candidates_task_external_id")),
    )
    op.create_index(op.f("ix_candidates_task_id_rank"), "candidates", ["task_id", "rank"])

    op.create_table(
        "confirm_tokens",
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("user_id", sa.String(64), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("candidate_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("expires_at", UTCDateTime(), nullable=False),
        sa.Column("used_at", UTCDateTime(), nullable=True),
        sa.Column("revoked_at", UTCDateTime(), nullable=True),
        sa.PrimaryKeyConstraint("token_hash", name=op.f("pk_confirm_tokens")),
        sa.ForeignKeyConstraint(
            ["task_id"], ["tasks.id"], name=op.f("fk_confirm_tokens_task_id_tasks")
        ),
        sa.ForeignKeyConstraint(
            ["candidate_id"],
            ["candidates.id"],
            name=op.f("fk_confirm_tokens_candidate_id_candidates"),
        ),
    )
    op.create_index(op.f("ix_confirm_tokens_task_id"), "confirm_tokens", ["task_id"])

    op.create_table(
        "reservations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.String(64), nullable=False),
        sa.Column("candidate_id", sa.Uuid(), nullable=False),
        sa.Column("module", sa.String(16), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("location", sa.String(200), nullable=True),
        sa.Column("confirmation_code", sa.String(64), nullable=False),
        sa.Column("starts_at", UTCDateTime(), nullable=False),
        sa.Column("ends_at", UTCDateTime(), nullable=True),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_reservations")),
        sa.ForeignKeyConstraint(
            ["task_id"], ["tasks.id"], name=op.f("fk_reservations_task_id_tasks")
        ),
        sa.ForeignKeyConstraint(
            ["candidate_id"],
            ["candidates.id"],
            name=op.f("fk_reservations_candidate_id_candidates"),
        ),
        sa.UniqueConstraint("task_id", name=op.f("uq_reservations_task_id")),
    )

    op.create_table(
        "watches",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.String(64), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=True),
        sa.Column("module", sa.String(16), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("term_code", sa.String(8), nullable=False),
        sa.Column("subject_code", sa.String(8), nullable=False),
        sa.Column("course_id", sa.String(16), nullable=False),
        sa.Column("class_number", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("last_open_seats", sa.Integer(), nullable=True),
        sa.Column("open_seq", sa.Integer(), nullable=False),
        sa.Column("last_checked_at", UTCDateTime(), nullable=True),
        sa.Column("next_check_at", UTCDateTime(), nullable=False),
        sa.Column("consecutive_errors", sa.Integer(), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_watches")),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], name=op.f("fk_watches_task_id_tasks")),
        sa.CheckConstraint(
            "status IN ('active', 'paused', 'triggered')", name=op.f("ck_watches_status")
        ),
    )
    op.create_index(op.f("ix_watches_user_id_created_at"), "watches", ["user_id", "created_at"])
    op.create_index(op.f("ix_watches_status_next_check_at"), "watches", ["status", "next_check_at"])

    op.create_table(
        "alerts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.String(64), nullable=False),
        sa.Column("watch_id", sa.Uuid(), nullable=False),
        sa.Column("open_seq", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("message", sa.String(500), nullable=False),
        sa.Column("url", sa.String(500), nullable=True),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("delivered_at", UTCDateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_alerts")),
        sa.ForeignKeyConstraint(
            ["watch_id"], ["watches.id"], name=op.f("fk_alerts_watch_id_watches")
        ),
        sa.UniqueConstraint("watch_id", "open_seq", name=op.f("uq_alerts_watch_open_seq")),
    )
    op.create_index(op.f("ix_alerts_user_id_created_at"), "alerts", ["user_id", "created_at"])

    op.create_table(
        "user_preferences",
        sa.Column("user_id", sa.String(64), nullable=False),
        sa.Column("preferred_time", sa.String(16), nullable=False),
        sa.Column("notification_channel", sa.String(16), nullable=False),
        sa.Column("avoid_fridays", sa.Boolean(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
        sa.PrimaryKeyConstraint("user_id", name=op.f("pk_user_preferences")),
        sa.CheckConstraint(
            "preferred_time IN ('any', 'morning', 'afternoon', 'evening')",
            name=op.f("ck_user_preferences_preferred_time"),
        ),
        sa.CheckConstraint(
            "notification_channel IN ('browser', 'email', 'both')",
            name=op.f("ck_user_preferences_notification_channel"),
        ),
    )

    op.create_table(
        "api_tokens",
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("user_id", sa.String(64), nullable=False),
        sa.Column("label", sa.String(100), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("revoked_at", UTCDateTime(), nullable=True),
        sa.PrimaryKeyConstraint("token_hash", name=op.f("pk_api_tokens")),
    )


def downgrade() -> None:
    op.drop_table("api_tokens")
    op.drop_table("user_preferences")
    op.drop_index(op.f("ix_alerts_user_id_created_at"), table_name="alerts")
    op.drop_table("alerts")
    op.drop_index(op.f("ix_watches_status_next_check_at"), table_name="watches")
    op.drop_index(op.f("ix_watches_user_id_created_at"), table_name="watches")
    op.drop_table("watches")
    op.drop_table("reservations")
    op.drop_index(op.f("ix_confirm_tokens_task_id"), table_name="confirm_tokens")
    op.drop_table("confirm_tokens")
    op.drop_index(op.f("ix_candidates_task_id_rank"), table_name="candidates")
    op.drop_table("candidates")
    # Rows using a new reason code would break the old constraint; remove them first.
    op.execute(
        "DELETE FROM task_events WHERE reason_code IN "
        "('no_results', 'commit_authorized', 'verification_failed', 'seat_opened')"
    )
    _set_reasons(OLD_REASONS)
    with op.batch_alter_table("tasks") as batch:
        batch.drop_column("outcome")
        batch.drop_column("selected_candidate_id")
