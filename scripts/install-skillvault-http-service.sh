#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
UNIT_DIR="$HOME/.config/systemd/user"
UNIT_PATH="$UNIT_DIR/skillvault-mcp-http.service"
SCRIPT_PATH="$ROOT_DIR/scripts/skillvault-http.sh"

mkdir -p "$UNIT_DIR"

cat > "$UNIT_PATH" <<EOF
[Unit]
Description=Skill Vault MCP HTTP Server
After=default.target

[Service]
Type=simple
WorkingDirectory=$ROOT_DIR
ExecStart=$SCRIPT_PATH
Restart=always
RestartSec=5
Environment=OLLAMA_BASE_URL=http://host.docker.internal:11434

[Install]
WantedBy=default.target
EOF

systemctl --user daemon-reload
systemctl --user enable --now skillvault-mcp-http.service
systemctl --user status --no-pager skillvault-mcp-http.service || true

echo "Installed: $UNIT_PATH"
