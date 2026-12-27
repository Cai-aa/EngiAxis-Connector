#!/usr/bin/env bash
set -euo pipefail
PLUGIN_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
rm -f "$PLUGIN_ROOT/doubao-mcp-config.json" "$PLUGIN_ROOT/doubao-extension/local-url.json"
echo "[OK] Cleaned generated Doubao helper files for engiaxis-connector-suite."
