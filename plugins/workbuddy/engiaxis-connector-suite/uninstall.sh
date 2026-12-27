#!/usr/bin/env bash
set -euo pipefail
if [[ -n "${WORKBUDDY_HOME:-}" ]]; then TARGET_DIR="$WORKBUDDY_HOME"; elif [[ -d "$HOME/.workbuddy-ai" ]]; then TARGET_DIR="$HOME/.workbuddy-ai"; else TARGET_DIR="$HOME/.workbuddy"; fi
MCP_JSON="$TARGET_DIR/mcp.json"
if [[ -f "$MCP_JSON" ]]; then
  node -e 'const fs=require("fs");const [file,name]=process.argv.slice(1);try{const r=JSON.parse(fs.readFileSync(file,"utf8"));if(r&&r.mcpServers&&name in r.mcpServers){delete r.mcpServers[name];fs.writeFileSync(file,JSON.stringify(r,null,2)+"\n","utf8");}}catch{}' "$MCP_JSON" "engiaxis-connector-suite"
fi
echo "[OK] Removed engiaxis-connector-suite from $MCP_JSON"
