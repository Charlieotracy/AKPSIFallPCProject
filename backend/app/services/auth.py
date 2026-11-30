"""Bearer API tokens. Plaintext tokens are shown once by scripts/create_token.py and never
stored: the table keeps SHA-256 hashes only."""

from __future__ import annotations

import hashlib
import re
import secrets

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import ApiTokenRow
from app.db.types import utcnow

TOKEN_PREFIX = "jevuw_"
_USER_ID = re.compile(r"[A-Za-z0-9_.@-]{1,64}")


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


async def create_api_token(session: AsyncSession, *, user_id: str, label: str) -> str:
    if not _USER_ID.fullmatch(user_id):
        raise ValueError("user_id must be 1-64 letters, digits or _.@-")
    token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    session.add(
        ApiTokenRow(
            token_hash=hash_token(token), user_id=user_id, label=label[:100], created_at=utcnow()
        )
    )
    await session.flush()
    return token


async def resolve_api_token(session: AsyncSession, token: str) -> str | None:
    if not token.startswith(TOKEN_PREFIX) or len(token) > 200:
        return None
    result = await session.execute(
        select(ApiTokenRow.user_id).where(
            ApiTokenRow.token_hash == hash_token(token), ApiTokenRow.revoked_at.is_(None)
        )
    )
    return result.scalar_one_or_none()


async def revoke_api_tokens(session: AsyncSession, *, user_id: str) -> int:
    result = await session.execute(
        update(ApiTokenRow)
        .where(ApiTokenRow.user_id == user_id, ApiTokenRow.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )
    return result.rowcount
