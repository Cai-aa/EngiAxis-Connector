import { z } from 'zod'
import { errorResponse, jsonResponse } from '../bridge.mjs'
import { layerPropFields, pidOpt, pointOpt, spaceOpt } from '../schemas.mjs'

export function registerEditingTools(server, bridge) {
  server.registerTool(
    'autocad_modify_entities',
    {
      title: 'Modify Entity Properties',
      description: 'Batch update layer, color, linetype, lineweight, visibility, text content/height, radius, rotation, closed state, or hatch pattern by handles.',
      inputSchema: {
        handles: z.array(z.string().min(1)).min(1),
        ...layerPropFields,
        text_content: z.string().optional(),
        text_height: z.number().positive().optional(),
        rotation_deg: z.number().finite().optional(),
        radius: z.number().positive().optional(),
        closed: z.boolean().optional(),
        hatch_pattern: z.string().min(1).optional(),
        hatch_scale: z.number().positive().optional(),
        pid: pidOpt,
      },
      annotations: { openWorldHint: false },
    },
    async ({ pid, ...params }) => {
      try { return jsonResponse(await bridge.call('modify_entities', params, { pid })) }
      catch (err) { return errorResponse(err) }
    },
  )

  server.registerTool(
    'autocad_transform_entities',
    {
      title: 'Transform Entities',
      description: 'Move, copy, rotate, scale, or mirror entities by handle list with optional keep_source retention.',
      inputSchema: {
        action: z.enum(['move', 'copy', 'rotate', 'scale', 'mirror']),
        handles: z.array(z.string().min(1)).min(1),
        displacement: pointOpt.optional(),
        count: z.number().int().min(1).max(100).optional(),
        base_point: pointOpt.optional(),
        angle_deg: z.number().finite().optional(),
        factor: z.number().finite().optional(),
        axis_p1: pointOpt.optional(),
        axis_p2: pointOpt.optional(),
        keep_source: z.boolean().optional(),
        pid: pidOpt,
      },
      annotations: { openWorldHint: false },
    },
    async ({ pid, ...params }) => {
      try { return jsonResponse(await bridge.call('transform_entities', params, { pid })) }
      catch (err) { return errorResponse(err) }
    },
  )

  server.registerTool(
    'autocad_array_entities',
    {
      title: 'Rectangular / Polar Array',
      description: 'Clone selected entity handles into a rectangular (rows x cols) or polar (circular) pattern.',
      inputSchema: {
        kind: z.enum(['rectangular', 'polar']),
        handles: z.array(z.string().min(1)).min(1),
        rows: z.number().int().min(1).max(100).optional(),
        columns: z.number().int().min(1).max(100).optional(),
        row_spacing: z.number().finite().optional(),
        col_spacing: z.number().finite().optional(),
        angle_deg: z.number().finite().optional(),
        center: pointOpt.optional(),
        count: z.number().int().min(2).max(360).optional(),
        fill_angle_deg: z.number().finite().optional(),
        rotate_items: z.boolean().optional(),
        pid: pidOpt,
      },
      annotations: { openWorldHint: false },
    },
    async ({ pid, ...params }) => {
      try { return jsonResponse(await bridge.call('array_entities', params, { pid })) }
      catch (err) { return errorResponse(err) }
    },
  )

  server.registerTool(
    'autocad_geometry_ops',
    {
      title: 'Offset, Fillet, Chamfer, Join & Explode',
      description: 'Perform CAD geometric edits: offset curves, fillet/chamfer two lines, join contiguous lines into polylines, or explode blocks/polylines.',
      inputSchema: {
        action: z.enum(['offset', 'fillet', 'chamfer', 'join_polylines', 'explode']),
        handles: z.array(z.string().min(1)).min(1),
        distance: z.number().finite().optional(),
        side_point: pointOpt.optional(),
        radius: z.number().min(0).optional(),
        dist1: z.number().min(0).optional(),
        dist2: z.number().min(0).optional(),
        tolerance: z.number().positive().optional(),
        keep_source: z.boolean().optional(),
        pid: pidOpt,
      },
      annotations: { openWorldHint: false },
    },
    async ({ pid, ...params }) => {
      try { return jsonResponse(await bridge.call('geometry_ops', params, { pid })) }
      catch (err) { return errorResponse(err) }
    },
  )

  server.registerTool(
    'autocad_erase_entities',
    {
      title: 'Guarded Erase Entities',
      description: 'Delete entities by handles or layer/types filter. Defaults to dry_run=true; requires dry_run=false and confirm=true to delete.',
      inputSchema: {
        handles: z.array(z.string().min(1)).optional(),
        layer: z.string().min(1).optional(),
        types: z.array(z.string().min(1)).optional(),
        space: spaceOpt,
        dry_run: z.boolean().optional(),
        confirm: z.boolean().optional(),
        pid: pidOpt,
      },
      annotations: { destructiveHint: true, openWorldHint: false },
    },
    async ({ pid, ...params }) => {
      try { return jsonResponse(await bridge.call('erase_entities', params, { pid })) }
      catch (err) { return errorResponse(err) }
    },
  )
}
