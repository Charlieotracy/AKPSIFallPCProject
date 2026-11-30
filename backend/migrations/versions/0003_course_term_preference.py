"""Add user_preferences.course_term: the semester course searches default to.

Literal values on purpose, like 0001/0002. Null means the user hasn't chosen one.

Revision ID: 0003
Revises: 0002
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("user_preferences") as batch:
        batch.add_column(sa.Column("course_term", sa.String(4), nullable=True))
        batch.create_check_constraint(
            op.f("ck_user_preferences_course_term"),
            "course_term IS NULL OR course_term IN ('1272', '1274')",
        )


def downgrade() -> None:
    with op.batch_alter_table("user_preferences") as batch:
        batch.drop_constraint(op.f("ck_user_preferences_course_term"), type_="check")
        batch.drop_column("course_term")
