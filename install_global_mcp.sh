#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$SCRIPT_DIR"
PYTHON_BIN_DEFAULT="$PROJECT_ROOT/.venv/bin/python"
OLLAMA_BASE_URL_DEFAULT="http://172.23.112.1:11434"
HTTP_URL_DEFAULT="http://127.0.0.1:38000/mcp"
VSCODE_USER_MCP_PATH_DEFAULT="$HOME/.vscode-server/data/User/mcp.json"
OPENCODE_GLOBAL_CONFIG_DEFAULT="$HOME/.config/opencode/opencode.json"

MODE="install"
USE_DOCKER="false"
PYTHON_BIN="$PYTHON_BIN_DEFAULT"
OLLAMA_BASE_URL="$OLLAMA_BASE_URL_DEFAULT"
HTTP_URL="$HTTP_URL_DEFAULT"
VSCODE_USER_MCP_PATH="$VSCODE_USER_MCP_PATH_DEFAULT"
OPENCODE_GLOBAL_CONFIG="$OPENCODE_GLOBAL_CONFIG_DEFAULT"

usage() {
  cat <<'EOF'
Usage: install_global_mcp.sh [options]

Options:
  --docker                 Install the Docker/HTTP MCP entries instead of native stdio
  --http                   Alias for --docker
  --python PATH            Override the Python interpreter used by the native MCP entry
  --ollama-url URL         Override OLLAMA_BASE_URL for installed entries
  --http-url URL           Override the remote HTTP MCP URL
  --vscode-mcp PATH        Override the global VS Code mcp.json path
  --opencode-config PATH   Override the global OpenCode config path
  --dry-run                Print merged configs but do not write anything
  --remove                 Remove the installed skillvault global entries instead of adding them
  -h, --help               Show this help text

The script creates timestamped backups before modifying files.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --docker)
      USE_DOCKER="true"
      shift
      ;;
    --http)
      USE_DOCKER="true"
      shift
      ;;
    --python)
      PYTHON_BIN="$2"
      shift 2
      ;;
    --ollama-url)
      OLLAMA_BASE_URL="$2"
      shift 2
      ;;
    --http-url)
      HTTP_URL="$2"
      shift 2
      ;;
    --vscode-mcp)
      VSCODE_USER_MCP_PATH="$2"
      shift 2
      ;;
    --opencode-config)
      OPENCODE_GLOBAL_CONFIG="$2"
      shift 2
      ;;
    --dry-run)
      MODE="dry-run"
      shift
      ;;
    --remove)
      MODE="remove"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 1
      ;;
  esac
done

if [[ "$USE_DOCKER" == "false" && ! -x "$PYTHON_BIN" && "$MODE" != "remove" ]]; then
  echo "Python interpreter not found or not executable: $PYTHON_BIN" >&2
  exit 1
fi

if ! command -v python3 >/dev/null 2>&1; then
  echo "python3 is required" >&2
  exit 1
fi

mkdir -p "$(dirname "$VSCODE_USER_MCP_PATH")"
mkdir -p "$(dirname "$OPENCODE_GLOBAL_CONFIG")"

if [[ ! -f "$VSCODE_USER_MCP_PATH" ]]; then
  printf '{\n  "servers": {},\n  "inputs": []\n}\n' > "$VSCODE_USER_MCP_PATH"
fi

if [[ ! -f "$OPENCODE_GLOBAL_CONFIG" ]]; then
  printf '{\n  "$schema": "https://opencode.ai/config.json",\n  "mcp": {}\n}\n' > "$OPENCODE_GLOBAL_CONFIG"
fi

TMP_VSCODE="$(mktemp)"
TMP_OPENCODE="$(mktemp)"
cleanup() {
  rm -f "$TMP_VSCODE" "$TMP_OPENCODE"
}
trap cleanup EXIT

python3 - <<'PY' "$PROJECT_ROOT" "$PYTHON_BIN" "$OLLAMA_BASE_URL" "$HTTP_URL" "$USE_DOCKER" "$TMP_VSCODE" "$TMP_OPENCODE"
import json
import sys
from pathlib import Path

project_root = Path(sys.argv[1])
python_bin = sys.argv[2]
ollama_url = sys.argv[3]
http_url = sys.argv[4]
use_docker = sys.argv[5] == "true"
vscode_path = Path(sys.argv[6])
opencode_path = Path(sys.argv[7])

if use_docker:
    vscode_server = {
        "type": "http",
        "url": http_url,
    }
    opencode_server = {
        "type": "remote",
        "url": http_url,
        "enabled": True,
        "oauth": False,
    }
else:
    vscode_server = {
        "type": "stdio",
        "command": python_bin,
        "args": [str(project_root / "skill_vault_mcp.py"), "--transport", "stdio"],
        "env": {
            "SKILL_VAULT_ROOT": str(project_root),
            "OLLAMA_BASE_URL": ollama_url,
        },
    }
    opencode_server = {
        "type": "local",
        "command": [python_bin, str(project_root / "skill_vault_mcp.py"), "--transport", "stdio"],
        "enabled": True,
        "environment": {
            "SKILL_VAULT_ROOT": str(project_root),
            "OLLAMA_BASE_URL": ollama_url,
        },
    }

vscode_path.write_text(json.dumps({"skillvault": vscode_server}, indent=2) + "\n", encoding="utf-8")
opencode_path.write_text(json.dumps({"skillvault": opencode_server}, indent=2) + "\n", encoding="utf-8")
PY

merge_or_remove() {
  local target_file="$1"
  local incoming_file="$2"
  local root_key="$3"

  python3 - <<'PY' "$target_file" "$incoming_file" "$root_key" "$MODE"
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

target_path = Path(sys.argv[1])
incoming_path = Path(sys.argv[2])
root_key = sys.argv[3]
mode = sys.argv[4]

target = json.loads(target_path.read_text(encoding='utf-8'))
incoming = json.loads(incoming_path.read_text(encoding='utf-8'))

if root_key not in target or not isinstance(target[root_key], dict):
    target[root_key] = {}

for server_name in incoming:
    if mode == 'remove':
        target[root_key].pop(server_name, None)
    else:
        target[root_key][server_name] = incoming[server_name]

if target_path.exists() and mode != 'dry-run':
    timestamp = datetime.utcnow().strftime('%Y%m%d-%H%M%S')
    backup_path = target_path.with_suffix(target_path.suffix + f'.bak-{timestamp}')
    shutil.copy2(target_path, backup_path)
    print(f'backup={backup_path}')

output = json.dumps(target, indent=2) + '\n'
if mode == 'dry-run':
    print(f'--- {target_path} ---')
    print(output)
else:
    target_path.write_text(output, encoding='utf-8')
    print(f'updated={target_path}')
PY
}

merge_or_remove "$VSCODE_USER_MCP_PATH" "$TMP_VSCODE" "servers"
merge_or_remove "$OPENCODE_GLOBAL_CONFIG" "$TMP_OPENCODE" "mcp"

cat <<EOF

Done.
- VS Code global MCP file: $VSCODE_USER_MCP_PATH
- OpenCode global config: $OPENCODE_GLOBAL_CONFIG
- Mode: $MODE
- Runtime: $( [[ "$USE_DOCKER" == "true" ]] && echo http-remote || echo native-stdio )
EOF
