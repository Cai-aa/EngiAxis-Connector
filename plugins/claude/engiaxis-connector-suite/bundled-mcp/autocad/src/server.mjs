import { McpServer } from '@modelcontextprotocol/sdk/server/mcp.js'
import { StdioServerTransport } from '@modelcontextprotocol/sdk/server/stdio.js'
import { ListToolsRequestSchema } from '@modelcontextprotocol/sdk/types.js'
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

const SCHEMA_MAP_KEYS = new Set(['properties', '$defs', 'definitions', 'patternProperties', 'dependentSchemas'])

export function compactJsonSchemaLossless(node, isMap = false) {
  if (Array.isArray(node)) {
    return node.map(item => compactJsonSchemaLossless(item, false))
  }
  if (!node || typeof node !== 'object') {
    return node
  }
  if (isMap) {
    // Preserve every parameter/definition key name (e.g. "title" on autocad_draw_table).
    const mapped = {}
    for (const [k, v] of Object.entries(node)) {
      mapped[k] = compactJsonSchemaLossless(v, false)
    }
    return mapped
  }
  const out = {}
  for (const [k, v] of Object.entries(node)) {
    if (k === '$schema' || k === 'title') continue
    if (k === 'additionalProperties' && v === false) continue
    if (k === 'minLength' && v === 1) continue
    if (k === 'required' && Array.isArray(v) && v.length === 0) continue
    out[k] = SCHEMA_MAP_KEYS.has(k) && v && typeof v === 'object' && !Array.isArray(v)
      ? compactJsonSchemaLossless(v, true)
      : compactJsonSchemaLossless(v, false)
  }
  return out
}

function compactListedTool(tool) {
  const out = {
    name: tool.name,
    description: tool.description,
    inputSchema: compactJsonSchemaLossless(tool.inputSchema),
  }
  if (tool.annotations && typeof tool.annotations === 'object') {
    const cleanAnn = {}
    for (const [k, v] of Object.entries(tool.annotations)) {
      if (k === 'openWorldHint' && v === false) continue
      cleanAnn[k] = v
    }
    if (Object.keys(cleanAnn).length > 0) {
      out.annotations = cleanAnn
    }
  }
  return out
}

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

  // Losslessly compact tools/list wire output (strip redundant $schema, title,
  // additionalProperties:false, default openWorldHint:false, and SDK execution boilerplate).
  const requestHandlers = server.server?._requestHandlers
  const origListToolsHandler = requestHandlers?.get?.('tools/list')
  if (typeof origListToolsHandler === 'function') {
    server.server.setRequestHandler(ListToolsRequestSchema, async (req, extra) => {
      const res = await origListToolsHandler(req, extra)
      if (!res || !Array.isArray(res.tools)) return res
      return {
        ...res,
        tools: res.tools.map(compactListedTool),
      }
    })
  }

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
