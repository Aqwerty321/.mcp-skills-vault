#!/usr/bin/env bash
set -euo pipefail

UNIT_PATH="$HOME/.config/systemd/user/skillvault-mcp-http.service"

if systemctl --user list-unit-files | grep -q '^skillvault-mcp-http.service'; then
  systemctl --user disable --now skillvault-mcp-http.service || true
  systemctl --user daemon-reload
fi

rm -f "$UNIT_PATH"

echo "Removed: $UNIT_PATH"
