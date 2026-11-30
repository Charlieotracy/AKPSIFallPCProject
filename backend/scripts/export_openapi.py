"""Write the backend's OpenAPI schema to shared/schemas/openapi.json (the contract the
extension's shared/types.ts mirrors). tests/test_openapi.py fails when it is stale.

    uv run python scripts/export_openapi.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import Settings
from app.main import create_app

OUT = Path(__file__).resolve().parents[2] / "shared" / "schemas" / "openapi.json"


def render() -> str:
    settings = Settings(
        _env_file=None,
        app_env="test",
        dev_identity_enabled=True,
        database_url="sqlite+aiosqlite:///:memory:",
        watcher_enabled=False,
    )
    return json.dumps(create_app(settings).openapi(), indent=1, sort_keys=True) + "\n"


if __name__ == "__main__":
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(render(), encoding="utf-8")
    print(f"wrote {OUT}")
