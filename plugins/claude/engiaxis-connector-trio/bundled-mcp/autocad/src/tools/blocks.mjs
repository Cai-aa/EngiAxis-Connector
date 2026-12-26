import { z } from 'zod'
import { errorResponse, jsonResponse } from '../bridge.mjs'
import { layerPropFields, pidOpt, point2d, pointOpt, spaceOpt } from '../schemas.mjs'

export function registerBlockTools(server, bridge) {
  server.registerTool(
    'autocad_list_blocks',
    {
      title: 'List Block Definitions',
      description: 'List all user block definitions, entity counts, model instance counts, attribute tags, dynamic status, and xref status.',
      inputSchema: { pid: pidOpt },
      annotations: { readOnlyHint: true, openWorldHint: false },
    },
    async ({ pid }) => {
      try { return jsonResponse(await bridge.call('list_blocks', {}, { pid })) }
      catch (err) { return errorResponse(err) }
    },
  )

  server.registerTool(
    'autocad_create_block',
    {
      title: 'Create Block Definition',
      description: 'Define or overwrite a reusable block from existing handles or inline primitives plus optional ATTDEF attribute definitions.',
      inputSchema: {
        name: z.string().min(1),
        base_point: pointOpt.optional(),
        overwrite: z.boolean().optional(),
        source_handles: z.array(z.string().min(1)).optional(),
        entities: z.array(z.object({
          type: z.enum(['line', 'circle', 'arc', 'polyline', 'rectangle', 'polygon', 'point']),
          start: pointOpt.optional(),
          end: pointOpt.optional(),
          center: pointOpt.optional(),
          radius: z.number().positive().optional(),
          start_angle_deg: z.number().finite().optional(),
          end_angle_deg: z.number().finite().optional(),
          points: z.array(point2d).optional(),
          origin: point2d.optional(),
          width: z.number().positive().optional(),
          height: z.number().positive().optional(),
          closed: z.boolean().optional(),
          ...layerPropFields,
        })).optional(),
        attributes: z.array(z.object({
          tag: z.string().min(1),
          prompt: z.string().optional(),
          default_value: z.string().optional(),
          position: pointOpt.optional(),
          height: z.number().positive().optional(),
          style: z.string().min(1).optional(),
          ...layerPropFields,
        })).optional(),
        pid: pidOpt,
      },
      annotations: { openWorldHint: false },
    },
    async ({ pid, ...params }) => {
      try { return jsonResponse(await bridge.call('create_block', params, { pid })) }
      catch (err) { return errorResponse(err) }
    },
  )

  server.registerTool(
    'autocad_insert_block',
    {
      title: 'Insert Block Reference(s)',
      description: 'Insert one or batch BlockReferences with position, scale, rotation, layer, and ATTRIB values.',
      inputSchema: {
        block_name: z.string().min(1).optional(),
        position: pointOpt.optional(),
        scale: z.number().positive().optional(),
        rotation_deg: z.number().finite().optional(),
        attributes: z.record(z.string(), z.union([z.string(), z.number()])).optional(),
        insertions: z.array(z.object({
          block_name: z.string().min(1),
          position: pointOpt,
          scale: z.number().positive().optional(),
          scale_x: z.number().positive().optional(),
          scale_y: z.number().positive().optional(),
          rotation_deg: z.number().finite().optional(),
          attributes: z.record(z.string(), z.union([z.string(), z.number()])).optional(),
          ...layerPropFields,
        })).optional(),
        space: spaceOpt,
        ...layerPropFields,
        pid: pidOpt,
      },
      annotations: { openWorldHint: false },
    },
    async ({ pid, ...params }) => {
      try { return jsonResponse(await bridge.call('insert_block', params, { pid })) }
      catch (err) { return errorResponse(err) }
    },
  )

  server.registerTool(
    'autocad_manage_attributes',
    {
      title: 'Read / Update Block Attributes',
      description: 'Read or batch-update ATTRIB values on BlockReferences filtered by handles or block_name (e.g. title blocks, door/window tags).',
      inputSchema: {
        action: z.enum(['read', 'update']),
        handles: z.array(z.string().min(1)).optional(),
        block_name: z.string().min(1).optional(),
        values: z.record(z.string(), z.union([z.string(), z.number()])).optional(),
        space: spaceOpt,
        pid: pidOpt,
      },
      annotations: { openWorldHint: false },
    },
    async ({ pid, ...params }) => {
      try { return jsonResponse(await bridge.call('manage_attributes', params, { pid })) }
      catch (err) { return errorResponse(err) }
    },
  )
}
