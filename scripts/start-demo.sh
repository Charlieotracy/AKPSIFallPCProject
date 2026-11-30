#!/usr/bin/env bash
# Build the MV3 side panel, migrate the local database, and serve the fixture demo.
set -euo pipefail

project_dir="$(cd "$(dirname "$0")/.." && pwd)"
cd "$project_dir"
for program in uv node npm; do
  if ! command -v "$program" >/dev/null; then
    echo "Install $program and rerun ./scripts/start-demo.sh." >&2
    exit 1
  fi
done

(
  cd extension
  npm ci --prefer-offline --no-audit --no-fund
  npm run compile
  npm run build
)

cd backend
export APP_ENV=local
export DEV_IDENTITY_ENABLED=true
uv sync --locked
uv run --no-sync alembic upgrade head
echo "Load the unpacked extension from $project_dir/extension/.output/chrome-mv3"
echo "Local health check: http://127.0.0.1:8000/health"
exec uv run --no-sync uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000
