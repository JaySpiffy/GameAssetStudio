#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

MODE="${1:-${STUDIO_MODE:-}}"
if [ -z "$MODE" ] && [ -f ".env" ]; then
  MODE="$(grep -E '^STUDIO_MODE=' .env | tail -n 1 | cut -d= -f2- | tr -d '\r"' || true)"
fi
MODE="${MODE:-standard}"

case "$MODE" in
  lite) COMPOSE=(docker compose -f docker-compose.yml -f docker-compose.lite.yml) ;;
  remote) COMPOSE=(docker compose -f docker-compose.remote.yml) ;;
  standard) COMPOSE=(docker compose) ;;
  *)
    echo "Unknown mode '$MODE'. Use: $0 [standard|lite|remote]" >&2
    exit 1
    ;;
esac

# Containers Docker Compose counts as part of this project that are not this Studio's own
# three (for example a second copy started from another folder with the same name).
# "down" or "up" here would stop or replace them.
OTHER_COPIES="$("${COMPOSE[@]}" ps -a --format '{{.Name}}' 2>/dev/null \
  | grep -vxE 'game-asset-studio|game-asset-studio-ui|game-asset-studio-audio' || true)"

echo "Stopping Spiffy Asset Studio ($MODE mode) and releasing GPU VRAM..."
if [ -n "$OTHER_COPIES" ]; then
  echo "Another copy's containers share this Docker project; stopping only this Studio's containers:"
  echo "$OTHER_COPIES" | sed 's/^/  /'
  docker stop game-asset-studio-ui game-asset-studio-audio game-asset-studio 2>/dev/null || true
else
  "${COMPOSE[@]}" down
fi
