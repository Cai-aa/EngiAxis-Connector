import { existsSync, readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const pluginRoot = resolve(here, '..', '..');
const connectorJs = resolve(pluginRoot, 'runtime', 'connector.mjs');
const bundledDir = resolve(pluginRoot, 'bundled-mcp');
const pubKeyPath = resolve(pluginRoot, 'runtime', 'public-key.pem');
const actUrlPath = resolve(pluginRoot, 'runtime', 'activation-url.txt');

process.env.ENGIAXIS_EDITION = process.env.ENGIAXIS_EDITION || 'suite';
process.env.ENGIAXIS_PRIMARY_HOST = process.env.ENGIAXIS_PRIMARY_HOST || 'antigravity';
process.env.ENGIAXIS_PLUGIN_ROOT = process.env.ENGIAXIS_PLUGIN_ROOT || pluginRoot;
process.env.ENGIAXIS_BUNDLED_MCP_DIR = process.env.ENGIAXIS_BUNDLED_MCP_DIR || bundledDir;
process.env.ENGIAXIS_PUBLIC_KEY_PATH = process.env.ENGIAXIS_PUBLIC_KEY_PATH || pubKeyPath;
if (!process.env.ENGIAXIS_ACTIVATION_URL && existsSync(actUrlPath)) {
  const url = readFileSync(actUrlPath, 'utf8').trim();
  if (url) process.env.ENGIAXIS_ACTIVATION_URL = url;
}

const extraArgs = process.argv.slice(2);
process.argv = [process.execPath, connectorJs, 'sidecar', '--edition', process.env.ENGIAXIS_EDITION, ...extraArgs];
await import(pathToFileURL(connectorJs).href);
