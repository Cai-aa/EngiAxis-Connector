import { z } from 'zod'
import { errorResponse, jsonResponse } from '../bridge.mjs'
import { layerPropFields, pidOpt, pointOpt, spaceOpt } from '../schemas.mjs'

export function registerAnnotationTools(server, bridge) {
  server.registerTool(
    'autocad_draw_text',
    {
      title: 'Draw Text / MText',
      description: 'Batch create single-line DBText or multi-line MText annotations (full UTF-8 Chinese support) with style, height, alignment, and rotation.',
      inputSchema: {
        items: z.array(z.object({
          kind: z.enum(['text', 'mtext']).optional(),
          text: z.string().min(1),
          position: pointOpt,
          height: z.number().positive().optional(),
          rotation_deg: z.number().finite().optional(),
          width: z.number().min(0).optional(),
          alignment: z.enum(['left', 'center', 'middle_center', 'middle_left', 'right']).optional(),
          attachment: z.enum(['top_left', 'top_center', 'top_right', 'middle_left', 'middle_center', 'middle_right', 'bottom_left', 'bottom_center', 'bottom_right']).optional(),
          style: z.string().min(1).optional(),
          line_spacing: z.number().positive().optional(),
          background_mask: z.boolean().optional(),
          ...layerPropFields,
        })).min(1),
        space: spaceOpt,
        default_layer: z.string().min(1).optional(),
        pid: pidOpt,
      },
      annotations: { openWorldHint: false },
    },
    async ({ pid, ...params }) => {
      try { return jsonResponse(await bridge.call('draw_text', params, { pid })) }
      catch (err) { return errorResponse(err) }
    },
  )

  server.registerTool(
    'autocad_draw_dimensions',
    {
      title: 'Draw Engineering Dimensions',
      description: 'Batch create aligned, linear/rotated, radial, diameter, angular, ordinate, or arc_length dimensions with optional text_override and dimstyle.',
      inputSchema: {
        dimensions: z.array(z.object({
          kind: z.enum(['aligned', 'linear', 'rotated', 'radial', 'diameter', 'angular', 'ordinate', 'arc_length']),
          point1: pointOpt.optional(),
          point2: pointOpt.optional(),
          dim_line_point: pointOpt.optional(),
          orientation: z.enum(['horizontal', 'vertical', 'rotated']).optional(),
          angle_deg: z.number().finite().optional(),
          center: pointOpt.optional(),
          vertex: pointOpt.optional(),
          chord_point: pointOpt.optional(),
          far_chord_point: pointOpt.optional(),
          arc_point: pointOpt.optional(),
          feature_point: pointOpt.optional(),
          leader_end_point: pointOpt.optional(),
          axis: z.enum(['x', 'y']).optional(),
          leader_length: z.number().min(0).optional(),
          text_override: z.string().optional(),
          dimstyle: z.string().min(1).optional(),
          scale: z.number().positive().optional(),
          ...layerPropFields,
        })).min(1),
        space: spaceOpt,
        default_layer: z.string().min(1).optional(),
        pid: pidOpt,
      },
      annotations: { openWorldHint: false },
    },
    async ({ pid, ...params }) => {
      try { return jsonResponse(await bridge.call('draw_dimensions', params, { pid })) }
      catch (err) { return errorResponse(err) }
    },
  )

  server.registerTool(
    'autocad_draw_leaders',
    {
      title: 'Draw Leaders & Balloons',
      description: 'Create MLeader callout notes with arrows or circular BOM item balloons.',
      inputSchema: {
        leaders: z.array(z.object({
          kind: z.enum(['mleader', 'balloon']).optional(),
          arrow_point: pointOpt,
          landing_point: pointOpt,
          text: z.string().min(1),
          text_height: z.number().positive().optional(),
          arrow_size: z.number().positive().optional(),
          balloon_radius: z.number().positive().optional(),
          style: z.string().min(1).optional(),
          ...layerPropFields,
        })).min(1),
        space: spaceOpt,
        default_layer: z.string().min(1).optional(),
        pid: pidOpt,
      },
      annotations: { openWorldHint: false },
    },
    async ({ pid, ...params }) => {
      try { return jsonResponse(await bridge.call('draw_leaders', params, { pid })) }
      catch (err) { return errorResponse(err) }
    },
  )

  server.registerTool(
    'autocad_draw_table',
    {
      title: 'Draw Native AutoCAD Table',
      description: 'Create a native AutoCAD Table entity for BOMs, door/window schedules, room area tables, or revision blocks.',
      inputSchema: {
        position: pointOpt,
        title: z.string().optional(),
        headers: z.array(z.string()).optional(),
        rows: z.array(z.array(z.union([z.string(), z.number()]))).optional(),
        col_widths: z.array(z.number().positive()).optional(),
        row_height: z.number().positive().optional(),
        header_height: z.number().positive().optional(),
        text_height: z.number().positive().optional(),
        text_style: z.string().min(1).optional(),
        space: spaceOpt,
        ...layerPropFields,
        pid: pidOpt,
      },
      annotations: { openWorldHint: false },
    },
    async ({ pid, ...params }) => {
      try { return jsonResponse(await bridge.call('draw_table', params, { pid })) }
      catch (err) { return errorResponse(err) }
    },
  )
}
