#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

python_bin="${SKILL_VAULT_PYTHON:-python}"

hash_file="$ROOT_DIR/.skills-cache/watch.sha256"
mkdir -p "$ROOT_DIR/.skills-cache"

compute_hash() {
  (
    find "$ROOT_DIR" -maxdepth 1 -type f -name '*.md' | sort
    find "$ROOT_DIR/learned" -type f -name '*.md' 2>/dev/null | sort
  ) | while read -r path; do
    sha256sum "$path"
  done | sha256sum | cut -d' ' -f1
}

last_hash=""
if [[ -f "$hash_file" ]]; then
  last_hash="$(cat "$hash_file")"
fi

while true; do
  current_hash="$(compute_hash)"
  if [[ "$current_hash" != "$last_hash" ]]; then
    echo "[skillvault-watch] change detected, rebuilding index" >&2
    if env \
      OLLAMA_BASE_URL="${OLLAMA_BASE_URL:-http://host.docker.internal:11434}" \
      SKILL_VAULT_ROOT="$ROOT_DIR" \
      SKILL_VAULT_QDRANT_URL="${SKILL_VAULT_QDRANT_URL:-http://qdrant:6333}" \
      "$python_bin" "$ROOT_DIR/skill_vault.py" build --profile quality >/tmp/skillvault-reindex.json; then
      printf '%s' "$current_hash" > "$hash_file"
      last_hash="$current_hash"
    else
      echo "[skillvault-watch] rebuild failed" >&2
    fi
  fi
  sleep 10
done
