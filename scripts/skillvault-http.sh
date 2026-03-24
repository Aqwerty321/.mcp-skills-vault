#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

export OLLAMA_BASE_URL="${OLLAMA_BASE_URL:-http://host.docker.internal:11434}"

docker compose up -d qdrant >/dev/null
docker compose up -d skillvault-watch >/dev/null
exec docker compose up skillvault-mcp-http
