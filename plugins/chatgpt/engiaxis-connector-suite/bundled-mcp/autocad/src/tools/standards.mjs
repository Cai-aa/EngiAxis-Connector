import { z } from 'zod'
import { errorResponse, jsonResponse } from '../bridge.mjs'
import { colorSchema, pidOpt, spaceOpt } from '../schemas.mjs'

export function registerStandardsTools(server, bridge) {
  server.registerTool(
    'autocad_manage_layers',
    {
      title: 'Manage Layers & Presets',
      description: 'List, create/update, set current, delete layers (with optional reassignment), or apply GB mechanical/architectural or ISO layer presets.',
      inputSchema: {
        action: z.enum(['list', 'create_or_update', 'set_current', 'delete', 'apply_preset']),
        name: z.string().min(1).optional(),
        move_to_layer: z.string().min(1).optional(),
        preset: z.enum(['gb_mechanical', 'gb_architectural', 'iso_general']).optional(),
        layers: z.array(z.object({
          name: z.string().min(1),
          color: colorSchema,
          linetype: z.string().min(1).optional(),
          lineweight: z.number().finite().optional(),
          is_plottable: z.boolean().optional(),
          is_off: z.boolean().optional(),
          is_frozen: z.boolean().optional(),
          is_locked: z.boolean().optional(),
          description: z.string().optional(),
          set_current: z.boolean().optional(),
        })).optional(),
        pid: pidOpt,
      },
      annotations: { openWorldHint: false },
    },
    async ({ pid, ...params }) => {
      try { return jsonResponse(await bridge.call('manage_layers', params, { pid })) }
      catch (err) { return errorResponse(err) }
    },
  )

  server.registerTool(
    'autocad_manage_styles',
    {
      title: 'Manage Text, Dim Styles & Linetypes',
      description: 'List or upsert Chinese/Unicode text styles (TrueType or SHX), dimension styles, and load standard linetypes (CENTER, HIDDEN, DASHED, PHANTOM).',
      inputSchema: {
        action: z.enum(['list_text_styles', 'upsert_text_style', 'list_dim_styles', 'upsert_dim_style', 'list_linetypes', 'load_linetypes']),
        name: z.string().min(1).optional(),
        typeface: z.string().min(1).optional().describe('TrueType font e.g. SimSun, SimHei, Microsoft YaHei, Arial.'),
        font_file: z.string().min(1).optional(),
        big_font: z.string().min(1).optional(),
        height: z.number().min(0).optional(),
        width_factor: z.number().positive().optional(),
        dimtxt: z.number().positive().optional(),
        dimasz: z.number().positive().optional(),
        dimscale: z.number().positive().optional(),
        dimdec: z.number().int().min(0).max(8).optional(),
        dimexo: z.number().min(0).optional(),
        dimexe: z.number().min(0).optional(),
        dimtad: z.number().int().min(0).max(4).optional(),
        text_style: z.string().min(1).optional(),
        set_current: z.boolean().optional(),
        linetypes: z.array(z.string().min(1)).optional(),
        pid: pidOpt,
      },
      annotations: { openWorldHint: false },
    },
    async ({ pid, ...params }) => {
      try { return jsonResponse(await bridge.call('manage_styles', params, { pid })) }
      catch (err) { return errorResponse(err) }
    },
  )

  server.registerTool(
    'autocad_standardize_layers',
    {
      title: 'Standardize Entity Layers',
      description: 'Batch remap entities from legacy layers or by entity type onto standard GB/ISO layers and optionally reset properties to ByLayer.',
      inputSchema: {
        layer_map: z.record(z.string(), z.string()).optional(),
        type_to_layer: z.record(z.string(), z.string()).optional(),
        reset_bylayer: z.boolean().optional(),
        space: spaceOpt,
        pid: pidOpt,
      },
      annotations: { openWorldHint: false },
    },
    async ({ pid, ...params }) => {
      try { return jsonResponse(await bridge.call('standardize_layers', params, { pid })) }
      catch (err) { return errorResponse(err) }
    },
  )
}
