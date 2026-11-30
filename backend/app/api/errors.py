"""Domain errors -> HTTP, in one place. Messages never include params values."""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.domain.errors import (
    CandidateNotFound,
    ConfirmationRequired,
    GuardedTransition,
    IllegalTransition,
    InvalidTaskParams,
    TaskNotFound,
    VersionConflict,
    WatchNotFound,
)

log = logging.getLogger(__name__)

_STATUS = [
    (TaskNotFound, 404, "task not found"),
    (CandidateNotFound, 404, "not found"),
    (WatchNotFound, 404, "not found"),
    (VersionConflict, 409, "task changed; reload it"),
    (IllegalTransition, 409, "that action isn't available for this task right now"),
    (ConfirmationRequired, 403, "explicit confirmation is required for this action"),
    (GuardedTransition, 403, "explicit confirmation is required for this action"),
    (InvalidTaskParams, 422, "invalid task parameters"),
]


def install_error_handlers(app: FastAPI) -> None:
    for exc_type, code, detail in _STATUS:

        async def handler(request: Request, exc: Exception, code=code, detail=detail):
            log.info("%s %s -> %s %s", request.method, request.url.path, code, type(exc).__name__)
            return JSONResponse({"detail": detail}, status_code=code)

        app.add_exception_handler(exc_type, handler)

    async def unexpected(request: Request, exc: Exception):
        log.exception("unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse({"detail": "internal error"}, status_code=500)

    app.add_exception_handler(Exception, unexpected)
