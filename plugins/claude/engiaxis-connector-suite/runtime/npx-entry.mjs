#!/usr/bin/env node
// Zero-download npx MCP entry for EngiAxis Connector (Doubao Desktop & universal STDIO clients).
import { dirname, join } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

const runtimeDir = dirname(fileURLToPath(import.meta.url))
const pluginRoot = dirname(runtimeDir)
const args = process.argv.slice(2)
const KNOWN_COMMANDS = new Set([
  'mcp', 'sidecar', 'wizard', 'status', 'detect', 'setup', 'probe',
  'activate', 'sync-host', 'machine-id', 'doubao-url', 'doubao-ui',
])
const first = args[0]
const hasSubcommand = Boolean(first && !first.startsWith('-') && KNOWN_COMMANDS.has(first))

const UNEXPANDED_MACRO_RE = /\$\{(?:__dirname|CLAUDE_PLUGIN_ROOT|CODEBUDDY_PLUGIN_ROOT|PLUGIN_ROOT)\}/
function resolveEnvPath(raw, fallback) {
  const trimmed = typeof raw === 'string' ? raw.trim() : ''
  if (!trimmed || UNEXPANDED_MACRO_RE.test(trimmed)) return fallback
  return trimmed
}

process.env.ENGIAXIS_PLUGIN_ROOT = resolveEnvPath(process.env.ENGIAXIS_PLUGIN_ROOT, pluginRoot)
process.env.ENGIAXIS_BUNDLED_MCP_DIR = resolveEnvPath(process.env.ENGIAXIS_BUNDLED_MCP_DIR, join(pluginRoot, 'bundled-mcp'))
process.env.ENGIAXIS_PUBLIC_KEY_PATH = resolveEnvPath(process.env.ENGIAXIS_PUBLIC_KEY_PATH, join(runtimeDir, 'public-key.pem'))

if (!hasSubcommand) {
  const hasHostFlag = args.includes('--primary-host') || args.includes('--host')
  const hasEditionFlag = args.includes('--edition')
  if (!hasHostFlag && !process.env.ENGIAXIS_PRIMARY_HOST) {
    process.env.ENGIAXIS_PRIMARY_HOST = 'doubao'
  }
  const injected = ['mcp']
  if (!hasEditionFlag) injected.push('--edition', "suite")
  if (!hasHostFlag) injected.push('--primary-host', process.env.ENGIAXIS_PRIMARY_HOST || 'doubao')
  process.argv.splice(2, 0, ...injected)
} else if (!args.includes('--edition')) {
  process.argv.splice(3, 0, '--edition', "suite")
}

await import(pathToFileURL(join(runtimeDir, 'connector.mjs')).href)
