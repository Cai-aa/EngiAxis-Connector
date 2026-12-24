import { McpServer } from '@modelcontextprotocol/sdk/server/mcp.js'
import { StdioServerTransport } from '@modelcontextprotocol/sdk/server/stdio.js'
import { pathToFileURL } from 'node:url'
import { createAutoCadBridge } from './bridge.mjs'
import { registerAnnotationTools } from './tools/annotations.mjs'
import { registerAuditTools } from './tools/audit.mjs'
import { registerBlockTools } from './tools/blocks.mjs'
import { registerDraftingTools } from './tools/drafting.mjs'
import { registerEditingTools } from './tools/editing.mjs'
import { registerInspectTools } from './tools/inspect.mjs'
import { registerLayoutTools } from './tools/layouts.mjs'
import { registerSessionTools } from './tools/session.mjs'
import { registerStandardsTools } from './tools/standards.mjs'

export function createAutoCadMcpServer(deps = {}) {
  const bridge = deps.bridge || createAutoCadBridge(deps.bridgeOverrides)
  const server = new McpServer({
    name: 'engiaxis-autocad-mcp',
    version: '1.0.0',
  })

  registerSessionTools(server, bridge, deps)
  registerInspectTools(server, bridge)
  registerDraftingTools(server, bridge)
  registerAnnotationTools(server, bridge)
  registerEditingTools(server, bridge)
  registerStandardsTools(server, bridge)
  registerBlockTools(server, bridge)
  registerLayoutTools(server, bridge)
  registerAuditTools(server, bridge)

  return server
}

async function main() {
  const server = createAutoCadMcpServer()
  const transport = new StdioServerTransport()
  await server.connect(transport)
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main().catch((err) => {
    process.stderr.write(`[engiaxis-autocad-mcp] Fatal startup error: ${err instanceof Error ? err.stack || err.message : String(err)}\n`)
    process.exit(1)
  })
}
