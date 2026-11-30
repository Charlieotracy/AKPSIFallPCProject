"""Local/test only: saved fixture pages and fixture seat controls for demos and tests.

Mounted only when APP_ENV is local or test (Settings.fixture_routes_enabled). The PrairieTest
pages are synthetic saved pages in fixtures/prairietest/, never a live site.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from app.api.common import CtxDep, UserDep

FIXTURE_PAGES = {"exam-slots.html", "signed-out.html"}


class SeatsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    term_code: str = Field(pattern=r"^\d{4}$")
    class_number: int = Field(ge=1)
    open_seats: int = Field(ge=0, le=1000)


def build_router(fixtures_dir: Path) -> APIRouter:
    router = APIRouter(tags=["dev"])

    @router.get("/fixtures/prairietest/{name}", include_in_schema=False)
    async def prairietest_page(name: str):
        if name not in FIXTURE_PAGES:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "no such fixture page")
        return FileResponse(fixtures_dir / "prairietest" / name, media_type="text/html")

    @router.post("/dev/fixtures/seats")
    async def set_seats(body: SeatsIn, user: UserDep, ctx: CtxDep) -> dict:
        if not ctx.course_source.set_open_seats(body.term_code, body.class_number, body.open_seats):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "no such package in the fixture catalog")
        return {
            "term_code": body.term_code,
            "class_number": body.class_number,
            "open_seats": body.open_seats,
        }

    @router.post("/dev/fixtures/reset")
    async def reset(user: UserDep, ctx: CtxDep) -> dict:
        ctx.course_source.reset()
        return {"reset": True}

    return router
