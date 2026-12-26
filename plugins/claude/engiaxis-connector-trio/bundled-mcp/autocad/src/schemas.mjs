import { z } from 'zod'

export const pidOpt = z.number().int().positive().optional()
export const spaceOpt = z.string().min(1).optional().describe('model|paper|layout')
export const point2d = z.array(z.number().finite()).length(2)
export const pointOpt = z.array(z.number().finite()).min(2).max(3)
export const colorSchema = z.union([
  z.number().int().min(0).max(256),
  z.string().min(1),
]).optional().describe('ACI|name|#RRGGBB')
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
  lineweight: z.number().finite().optional().describe('mm|-1 ByLayer'),
  visible: z.boolean().optional(),
}
