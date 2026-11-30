"""Shared dependencies for the action routes."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser, get_current_user
from app.db.session import get_session
from app.services.context import AppContext


def get_ctx(request: Request) -> AppContext:
    return request.app.state.ctx


UserDep = Annotated[CurrentUser, Depends(get_current_user)]
SessionDep = Annotated[AsyncSession, Depends(get_session)]
CtxDep = Annotated[AppContext, Depends(get_ctx)]
