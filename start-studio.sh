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

if [ -n "$OTHER_COPIES" ]; then
  echo "Another copy's containers share this Docker project:" >&2
  echo "$OTHER_COPIES" | sed 's/^/  /' >&2
  echo "Not starting: that could stop or replace them. Give the other copy its own" >&2
  echo "COMPOSE_PROJECT_NAME (for example in its .env), or stop it first. Nothing was changed." >&2
  exit 1
fi

case "$MODE" in
  lite) echo "Starting Spiffy Asset Studio in LITE mode (12 GB VRAM / 16-32 GB RAM)..." ;;
  remote) echo "Starting Spiffy Asset Studio in REMOTE mode (CPU UI -> remote ComfyUI)..." ;;
  standard) echo "Starting Spiffy Asset Studio (ComfyUI :8188 | Studio UI :8190 | Audio Studio :8192)..." ;;
esac
"${COMPOSE[@]}" up -d

echo "Containers started at http://127.0.0.1:8190. Use Setup Diagnostics to check services, dependencies and models."
echo "Neural audio weights require explicit setup; built-in procedural audio needs no model download."
