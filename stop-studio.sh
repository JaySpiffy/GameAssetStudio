#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

MODE="${1:-${STUDIO_MODE:-}}"
if [ -z "$MODE" ] && [ -f ".env" ]; then
  MODE="$(grep -E '^STUDIO_MODE=' .env | tail -n 1 | cut -d= -f2- | tr -d '\r"' || true)"
fi
MODE="${MODE:-standard}"

echo "Stopping Game Asset Studio ($MODE mode) and releasing GPU VRAM..."
case "$MODE" in
  lite)
    docker compose -f docker-compose.yml -f docker-compose.lite.yml down
    ;;
  remote)
    docker compose -f docker-compose.remote.yml down
    ;;
  standard)
    docker compose down
    ;;
  *)
    echo "Unknown mode '$MODE'. Use: ./stop-studio.sh [standard|lite|remote]" >&2
    exit 1
    ;;
esac
