#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

MODE="${1:-${STUDIO_MODE:-}}"
if [ -z "$MODE" ] && [ -f ".env" ]; then
  MODE="$(grep -E '^STUDIO_MODE=' .env | tail -n 1 | cut -d= -f2- | tr -d '\r"' || true)"
fi
MODE="${MODE:-standard}"

case "$MODE" in
  lite)
    echo "Starting Game Asset Studio in LITE mode (12 GB VRAM / 16-32 GB RAM)..."
    docker compose -f docker-compose.yml -f docker-compose.lite.yml up -d
    ;;
  remote)
    echo "Starting Game Asset Studio in REMOTE mode (CPU UI -> remote ComfyUI)..."
    docker compose -f docker-compose.remote.yml up -d
    ;;
  standard)
    echo "Starting Game Asset Studio (ComfyUI :8188 | Studio UI :8190 | Audio Studio :8192)..."
    docker compose up -d
    ;;
  *)
    echo "Unknown mode '$MODE'. Use: ./start-studio.sh [standard|lite|remote]" >&2
    exit 1
    ;;
esac

echo "Studio ready at http://127.0.0.1:8190"
