"""Request dependencies. `get_current_user` is the single identity seam.

Order:
1. `Authorization: Bearer <token>` present: it must be a valid, unrevoked API token
   (scripts/create_token.py); otherwise 401, even when the dev identity is enabled.
2. No header and DEV_IDENTITY_ENABLED (only allowed in local/test): the dev user.
3. Otherwise 401.
"""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import HTTPException, Request, status

from app.services.auth import resolve_api_token

DEV_USER_ID = "dev-user"


@dataclass(frozen=True)
class CurrentUser:
    id: str


def _unauthorized(detail: str = "not authenticated") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


async def get_current_user(request: Request) -> CurrentUser:
    header = request.headers.get("authorization")
    if header:
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            raise _unauthorized("malformed authorization header")
        async with request.app.state.sessionmaker() as session:
            user_id = await resolve_api_token(session, token.strip())
        if user_id is None:
            raise _unauthorized("invalid or revoked token")
        return CurrentUser(user_id)
    if request.app.state.settings.dev_identity_enabled:
        return CurrentUser(DEV_USER_ID)
    raise _unauthorized()
