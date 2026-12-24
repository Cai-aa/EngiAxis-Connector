import { mkdirSync, writeFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { z } from 'zod'
import { errorResponse, jsonResponse } from '../bridge.mjs'
import { pidOpt, spaceOpt, windowSchema } from '../schemas.mjs'
import { renderEntitiesToSvg } from '../svg-preview.mjs'

export function registerInspectTools(server, bridge) {
  server.registerTool(
    'autocad_inspect',
    {
      title: 'Inspect Active Drawing',
      description: 'Return structured drawing summary, entity counts by type/layer, layers, blocks, layouts, text/dim styles, xrefs, and sample entities.',
      inputSchema: {
        space: spaceOpt,
        layer: z.string().min(1).optional(),
        limit: z.number().int().min(1).max(1000).optional(),
        sections: z.array(z.enum(['summary', 'entities', 'layers', 'blocks', 'layouts', 'styles', 'xrefs'])).optional(),
        pid: pidOpt,
      },
      annotations: { readOnlyHint: true, openWorldHint: false },
    },
    async ({ pid, ...params }) => {
      try { return jsonResponse(await bridge.call('inspect', params, { pid })) }
      catch (err) { return errorResponse(err) }
    },
  )

  server.registerTool(
    'autocad_query_entities',
    {
      title: 'Query & Filter Entities',
      description: 'Filter entities by type, layer, handle list, bounding window, text regex, block name, or ACI color with pagination and geometry readback.',
      inputSchema: {
        space: spaceOpt,
        types: z.array(z.string().min(1)).optional(),
        layers: z.array(z.string().min(1)).optional(),
        handles: z.array(z.string().min(1)).optional(),
        block_name: z.string().min(1).optional(),
        text_pattern: z.string().min(1).optional(),
        color_index: z.number().int().min(0).max(256).optional(),
        window: windowSchema.optional(),
        offset: z.number().int().min(0).optional(),
        limit: z.number().int().min(1).max(2000).optional(),
        include_bounds: z.boolean().optional(),
        pid: pidOpt,
      },
      annotations: { readOnlyHint: true, openWorldHint: false },
    },
    async ({ pid, ...params }) => {
      try { return jsonResponse(await bridge.call('query_entities', params, { pid })) }
      catch (err) { return errorResponse(err) }
    },
  )

  server.registerTool(
    'autocad_measure',
    {
      title: 'Measure Geometry',
      description: 'Compute distance/angle between two points, exact entity lengths/areas/combined bounds, polygon area/perimeter, or overall drawing extents.',
      inputSchema: {
        mode: z.enum(['distance_angle', 'entity_metrics', 'polygon_area', 'extents']),
        point1: z.array(z.number().finite()).min(2).max(3).optional(),
        point2: z.array(z.number().finite()).min(2).max(3).optional(),
        points: z.array(z.array(z.number().finite()).length(2)).optional(),
        handles: z.array(z.string().min(1)).optional(),
        pid: pidOpt,
      },
      annotations: { readOnlyHint: true, openWorldHint: false },
    },
    async ({ pid, ...params }) => {
      try { return jsonResponse(await bridge.call('measure', params, { pid })) }
      catch (err) { return errorResponse(err) }
    },
  )

  server.registerTool(
    'autocad_view_capture',
    {
      title: 'Capture 2D SVG Preview',
      description: 'Render the active drawing (or filtered layers/window) to a crisp SVG vector preview file for visual verification.',
      inputSchema: {
        output_path: z.string().min(1).describe('Output .svg file path.'),
        space: spaceOpt,
        layers: z.array(z.string().min(1)).optional(),
        window: windowSchema.optional(),
        theme: z.enum(['dark', 'light']).optional(),
        width: z.number().int().min(320).max(4000).optional(),
        height: z.number().int().min(240).max(3000).optional(),
        limit: z.number().int().min(1).max(2000).optional(),
        pid: pidOpt,
      },
      annotations: { openWorldHint: false },
    },
    async ({ pid, output_path, space, layers, window, theme, width, height, limit }) => {
      try {
        const [queryRes, layerRes] = await Promise.all([
          bridge.call('query_entities', { space, layers, window, limit: limit || 1000, include_bounds: true }, { pid }),
          bridge.call('manage_layers', { action: 'list' }, { pid }),
        ])
        const svg = renderEntitiesToSvg(queryRes.entities || [], {
          layers: layerRes.layers || [],
          theme: theme || 'light',
          width: width || 1200,
          height: height || 800,
        })
        const full = resolve(output_path)
        mkdirSync(dirname(full), { recursive: true })
        writeFileSync(full, svg, 'utf8')
        return jsonResponse({ path: full, entity_count: (queryRes.entities || []).length, bytes: Buffer.byteLength(svg, 'utf8') })
      } catch (err) { return errorResponse(err) }
    },
  )
}
