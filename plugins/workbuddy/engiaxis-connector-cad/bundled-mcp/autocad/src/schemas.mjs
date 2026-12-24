import { z } from 'zod'

export const pidOpt = z.number().int().positive().optional().describe('Target AutoCAD process PID when multiple instances run.')
export const spaceOpt = z.string().min(1).optional().describe('Target space: "model" (default), "paper", or a layout name.')
export const point2d = z.array(z.number().finite()).length(2).describe('[x, y]')
export const pointOpt = z.array(z.number().finite()).min(2).max(3).describe('[x, y] or [x, y, z]')
export const colorSchema = z.union([
  z.number().int().min(0).max(256),
  z.string().min(1),
]).optional().describe('ACI 0..256, color name, or "#RRGGBB".')
export const windowSchema = z.object({
  min_x: z.number().finite(),
  min_y: z.number().finite(),
  max_x: z.number().finite(),
  max_y: z.number().finite(),
  mode: z.enum(['crossing', 'inside']).optional(),
})
export const layerPropFields = {
  layer: z.string().min(1).optional(),
  color: colorSchema,
  linetype: z.string().min(1).optional(),
  linetype_scale: z.number().positive().optional(),
  lineweight: z.number().finite().optional().describe('Lineweight in mm (e.g. 0.18, 0.25, 0.50) or -1 for ByLayer.'),
  visible: z.boolean().optional(),
}
