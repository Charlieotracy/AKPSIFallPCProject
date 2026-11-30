"""shared/schemas/openapi.json must match the app (regenerate: scripts/export_openapi.py)."""

from scripts.export_openapi import OUT, render


def test_committed_openapi_is_current():
    assert OUT.read_text(encoding="utf-8") == render(), (
        "API changed: run `uv run python scripts/export_openapi.py` and update "
        "extension/shared/types.ts to match"
    )
