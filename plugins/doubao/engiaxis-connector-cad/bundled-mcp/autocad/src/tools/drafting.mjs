import { z } from 'zod'
import { errorResponse, jsonResponse } from '../bridge.mjs'
import { layerPropFields, pidOpt, point2d, pointOpt, spaceOpt } from '../schemas.mjs'

const entityItemSchema = z.object({
  type: z.enum(['line', 'circle', 'arc', 'ellipse', 'polyline', 'lwpolyline', 'rectangle', 'polygon', 'spline', 'point', 'xline', 'ray', 'dimension']),
  start: pointOpt.optional(),
  end: pointOpt.optional(),
  center: pointOpt.optional(),
  radius: z.number().positive().optional(),
  diameter: z.number().positive().optional(),
  start_angle_deg: z.number().finite().optional(),
  end_angle_deg: z.number().finite().optional(),
  p1: point2d.optional(),
  p2: point2d.optional(),
  p3: point2d.optional(),
  major_axis: pointOpt.optional(),
  radius_ratio: z.number().positive().max(1).optional(),
  points: z.array(point2d).optional(),
  fit_points: z.array(pointOpt).optional(),
  bulges: z.array(z.number().finite()).optional(),
  width: z.number().finite().optional(),
  height: z.number().finite().optional(),
  origin: point2d.optional(),
  corner1: point2d.optional(),
  corner2: point2d.optional(),
  rotation_deg: z.number().finite().optional(),
  fillet_radius: z.number().min(0).optional(),
  sides: z.number().int().min(3).max(100).optional(),
  inscribed: z.boolean().optional(),
  degree: z.number().int().min(1).max(10).optional(),
  closed: z.boolean().optional(),
  position: pointOpt.optional(),
  base_point: pointOpt.optional(),
  direction: pointOpt.optional(),
  dim_line_point: pointOpt.optional(),
  text: z.string().optional(),
  ...layerPropFields,
})

export function registerDraftingTools(server, bridge) {
  server.registerTool(
    'autocad_draw',
    {
      title: 'Draw 2D Primitives',
      description: 'Atomically draw up to 500 entities (line, circle, arc, ellipse, bulged polyline, rectangle w/ fillet, polygon, spline, point, xline, ray).',
      inputSchema: {
        entities: z.array(entityItemSchema).min(1).max(500),
        space: spaceOpt,
        default_layer: z.string().min(1).optional(),
        pid: pidOpt,
      },
      annotations: { openWorldHint: false },
    },
    async ({ pid, ...params }) => {
      try { return jsonResponse(await bridge.call('draw', params, { pid })) }
      catch (err) { return errorResponse(err) }
    },
  )

  server.registerTool(
    'autocad_draw_hatch',
    {
      title: 'Create Hatch Fill',
      description: 'Create SOLID or pattern hatch (ANSI31, ANSI37, AR-CONC, NET, etc.) from closed entity boundary handles or explicit polygon vertex loops.',
      inputSchema: {
        pattern: z.string().min(1).optional().describe('Hatch pattern name, default ANSI31 or SOLID.'),
        scale: z.number().positive().optional(),
        angle_deg: z.number().finite().optional(),
        associative: z.boolean().optional(),
        boundary_handles: z.array(z.string().min(1)).optional(),
        island_handles: z.array(z.string().min(1)).optional(),
        boundary_loops: z.array(z.array(point2d).min(3)).optional(),
        space: spaceOpt,
        ...layerPropFields,
        pid: pidOpt,
      },
      annotations: { openWorldHint: false },
    },
    async ({ pid, ...params }) => {
      try { return jsonResponse(await bridge.call('draw_hatch', params, { pid })) }
      catch (err) { return errorResponse(err) }
    },
  )

  server.registerTool(
    'autocad_draw_centerlines',
    {
      title: 'Draw Centerlines & Marks',
      description: 'Generate CENTER-linetype cross marks for circles/holes and extended symmetry axis lines.',
      inputSchema: {
        circle_handles: z.array(z.string().min(1)).optional(),
        axes: z.array(z.object({
          start: pointOpt,
          end: pointOpt,
          extension: z.number().min(0).optional(),
        })).optional(),
        extension: z.number().min(0).optional(),
        linetype_scale: z.number().positive().optional(),
        layer: z.string().min(1).optional(),
        space: spaceOpt,
        pid: pidOpt,
      },
      annotations: { openWorldHint: false },
    },
    async ({ pid, ...params }) => {
      try { return jsonResponse(await bridge.call('draw_centerlines', params, { pid })) }
      catch (err) { return errorResponse(err) }
    },
  )

  server.registerTool(
    'autocad_draw_walls_and_openings',
    {
      title: 'Draw Architectural Walls & Openings',
      description: 'Draw double-line architectural walls with solid/pattern core hatch plus auto-split door leaf/swing arcs and window cutouts.',
      inputSchema: {
        segments: z.array(z.object({
          start: point2d,
          end: point2d,
          thickness: z.number().positive().optional(),
          alignment: z.enum(['center', 'left', 'right']).optional(),
          openings: z.array(z.object({
            offset: z.number().min(0),
            width: z.number().positive(),
            kind: z.enum(['door', 'window', 'opening']),
            swing_side: z.enum(['left', 'right']).optional(),
            swing_dir: z.enum(['in', 'out']).optional(),
          })).optional(),
        })).min(1),
        default_thickness: z.number().positive().optional(),
        hatch_walls: z.boolean().optional(),
        hatch_pattern: z.string().min(1).optional(),
        hatch_scale: z.number().positive().optional(),
        wall_layer: z.string().min(1).optional(),
        door_layer: z.string().min(1).optional(),
        window_layer: z.string().min(1).optional(),
        pid: pidOpt,
      },
      annotations: { openWorldHint: false },
    },
    async ({ pid, ...params }) => {
      try { return jsonResponse(await bridge.call('draw_walls_and_openings', params, { pid })) }
      catch (err) { return errorResponse(err) }
    },
  )

  server.registerTool(
    'autocad_draw_mechanical_features',
    {
      title: 'Draw Mechanical 2D Features',
      description: 'Generate standard mechanical 2D features: bolt_circle, slotted_hole, keyway_bore, gear_schematic, or GB section_cut_line.',
      inputSchema: {
        feature: z.enum(['bolt_circle', 'slotted_hole', 'keyway_bore', 'gear_schematic', 'section_cut_line']),
        center: point2d.optional(),
        pcd: z.number().positive().optional(),
        hole_diameter: z.number().positive().optional(),
        count: z.number().int().min(1).max(200).optional(),
        start_angle_deg: z.number().finite().optional(),
        length: z.number().positive().optional(),
        width: z.number().positive().optional(),
        angle_deg: z.number().finite().optional(),
        bore_diameter: z.number().positive().optional(),
        key_width: z.number().positive().optional(),
        key_depth: z.number().positive().optional(),
        module: z.number().positive().optional(),
        teeth: z.number().int().min(6).max(500).optional(),
        start: point2d.optional(),
        end: point2d.optional(),
        label: z.string().min(1).optional(),
        arrow_side: z.enum(['left', 'right']).optional(),
        arrow_length: z.number().positive().optional(),
        layer: z.string().min(1).optional(),
        pid: pidOpt,
      },
      annotations: { openWorldHint: false },
    },
    async ({ pid, ...params }) => {
      try { return jsonResponse(await bridge.call('draw_mechanical_features', params, { pid })) }
      catch (err) { return errorResponse(err) }
    },
  )
}
