"""Per-user ranking/notification preferences (Settings page)."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.courses.ranking import Preferences
from app.db.models import UserPreferencesRow
from app.db.types import utcnow

DEFAULTS = {
    "preferred_time": "any",
    "notification_channel": "browser",
    "avoid_fridays": False,
    "course_term": None,
}


async def get_preferences(session: AsyncSession, user_id: str) -> dict:
    row = await session.get(UserPreferencesRow, user_id)
    if row is None:
        return dict(DEFAULTS)
    return {
        "preferred_time": row.preferred_time,
        "notification_channel": row.notification_channel,
        "avoid_fridays": row.avoid_fridays,
        "course_term": row.course_term,
    }


async def ranking_preferences(session: AsyncSession, user_id: str) -> Preferences:
    prefs = await get_preferences(session, user_id)
    return Preferences(preferred_time=prefs["preferred_time"], avoid_fridays=prefs["avoid_fridays"])


async def put_preferences(session: AsyncSession, user_id: str, values: dict) -> dict:
    """Update only the keys in `values` (a partial PUT keeps the others)."""
    result = await session.execute(
        select(UserPreferencesRow).where(UserPreferencesRow.user_id == user_id)
    )
    row = result.scalar_one_or_none()
    if row is None:
        row = UserPreferencesRow(user_id=user_id, **DEFAULTS, updated_at=utcnow())
        session.add(row)
    for key, value in values.items():
        setattr(row, key, value)
    row.updated_at = utcnow()
    await session.flush()
    return await get_preferences(session, user_id)
