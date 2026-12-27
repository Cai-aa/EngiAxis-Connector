// Zero-arg, zero-env MCP entry for Doubao Desktop.
import { dirname, join } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

const pluginRoot = dirname(fileURLToPath(import.meta.url))
process.env.ENGIAXIS_PRIMARY_HOST ||= 'doubao'
process.env.ENGIAXIS_PLUGIN_ROOT ||= pluginRoot
process.env.ENGIAXIS_BUNDLED_MCP_DIR ||= join(pluginRoot, 'bundled-mcp')
process.env.ENGIAXIS_PUBLIC_KEY_PATH ||= join(pluginRoot, 'runtime', 'public-key.pem')
process.argv.splice(2, 0, 'mcp', '--edition', "suite", '--primary-host', 'doubao')
await import(pathToFileURL(join(pluginRoot, 'runtime', 'connector.mjs')).href)
