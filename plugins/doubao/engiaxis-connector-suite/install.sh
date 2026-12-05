#!/usr/bin/env bash
set -euo pipefail

PLUGIN_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONNECTOR_JS="$PLUGIN_ROOT/runtime/connector.mjs"
if [[ -n "${DOUBAO_USER_DATA_DIR:-}" ]]; then USER_DATA="$DOUBAO_USER_DATA_DIR"; elif [[ "$(uname)" == "Darwin" ]]; then USER_DATA="$HOME/Library/Application Support/Doubao"; else USER_DATA="${XDG_CONFIG_HOME:-$HOME/.config}/Doubao"; fi

node - "$PLUGIN_ROOT" "$CONNECTOR_JS" "$USER_DATA" "engiaxis-connector-suite" "suite" <<'EOF'
const fs = require('fs');
const path = require('path');
const { execFileSync } = require('child_process');
const [root, js, ud, name, ed] = process.argv.slice(2);
const entry = path.join(root, 'doubao-mcp.mjs');
const entrySrc = [
  '// Zero-arg, zero-env MCP entry for Doubao Desktop.',
  "import { dirname, join } from 'node:path'",
  "import { fileURLToPath, pathToFileURL } from 'node:url'",
  'const pluginRoot = dirname(fileURLToPath(import.meta.url))',
  "process.env.ENGIAXIS_PRIMARY_HOST ||= 'doubao'",
  'process.env.ENGIAXIS_PLUGIN_ROOT ||= pluginRoot',
  "process.env.ENGIAXIS_BUNDLED_MCP_DIR ||= join(pluginRoot, 'bundled-mcp')",
  "process.env.ENGIAXIS_PUBLIC_KEY_PATH ||= join(pluginRoot, 'runtime', 'public-key.pem')",
  `process.argv.splice(2, 0, 'mcp', '--edition', ${JSON.stringify(ed)}, '--primary-host', 'doubao')`,
  "await import(pathToFileURL(join(pluginRoot, 'runtime', 'connector.mjs')).href)",
  ''
].join('\n');
fs.writeFileSync(entry, entrySrc, 'utf8');
const shPath = path.join(root, 'engiaxis-doubao.sh');
const q = process.execPath.replace(/'/g, "'\\''");
const shSrc = [
  '#!/usr/bin/env bash',
  'set -euo pipefail',
  'DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"',
  `NODE_BIN='${q}'`,
  'if [[ ! -x "$NODE_BIN" ]]; then NODE_BIN="node"; fi',
  'exec "$NODE_BIN" "$DIR/doubao-mcp.mjs"',
  ''
].join('\n');
fs.writeFileSync(shPath, shSrc, 'utf8');
fs.chmodSync(shPath, 0o755);
const cfg = { mcpServers: { [name]: { type: 'stdio', command: shPath, args: [] } } };
const out = path.join(root, 'doubao-mcp-config.json');
fs.writeFileSync(out, JSON.stringify(cfg, null, 2) + '\n', 'utf8');
const url = execFileSync(process.execPath, [js, 'doubao-url', '--edition', ed], { encoding: 'utf8' }).trim();
const ext = path.join(root, 'doubao-extension');
if (fs.existsSync(ext) && url) fs.writeFileSync(path.join(ext, 'local-url.json'), JSON.stringify({ url }, null, 2) + '\n', 'utf8');
const skillsSrc = path.join(root, 'skills');
if (fs.existsSync(skillsSrc) && fs.existsSync(ud)) {
  for (const ent of fs.readdirSync(ud, { withFileTypes: true })) {
    if (!ent.isDirectory() || (ent.name !== 'Default' && !/^Profile \d+$/i.test(ent.name))) continue;
    const ws = path.join(ud, ent.name, '.doubao', 'agent_mode', 'workspace');
    if (!fs.existsSync(ws)) continue;
    const dst = path.join(ws, '.user_skills');
    fs.mkdirSync(dst, { recursive: true });
    for (const sk of fs.readdirSync(skillsSrc, { withFileTypes: true })) {
      if (sk.isDirectory()) fs.cpSync(path.join(skillsSrc, sk.name), path.join(dst, sk.name), { recursive: true, force: true });
    }
  }
}
console.log('[OK] 1-Line Command (0 args, 0 env): ' + shPath);
console.log('  MCP JSON file : ' + out);
console.log('  Fixed UI URL  : ' + url);
console.log('  MV3 SidePanel : ' + ext);
const uiSh = path.join(root, 'engiaxis-doubao-ui.sh');
fs.writeFileSync(uiSh, ['#!/usr/bin/env bash', 'set -euo pipefail', 'DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"', `NODE_BIN='${q}'`, 'if [[ ! -x "$NODE_BIN" ]]; then NODE_BIN="node"; fi', `nohup "$NODE_BIN" "$DIR/runtime/connector.mjs" doubao-ui --edition ${edition} --primary-host doubao --plugin-root "$DIR" >/dev/null 2>&1 &`, ''].join('\n'), 'utf8');
fs.chmodSync(uiSh, 0o755);
EOF
bash "$PLUGIN_ROOT/engiaxis-doubao-ui.sh" || true
if command -v pbcopy >/dev/null 2>&1; then printf "%s" "$PLUGIN_ROOT/engiaxis-doubao.sh" | pbcopy && echo "[OK] Copied 1-line command to clipboard."; fi
