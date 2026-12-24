import { z } from 'zod'
import { errorResponse, jsonResponse } from '../bridge.mjs'
import { pidOpt, point2d, pointOpt, spaceOpt, windowSchema } from '../schemas.mjs'

export function registerLayoutTools(server, bridge) {
  server.registerTool(
    'autocad_create_title_block',
    {
      title: 'Create GB/T / ISO Title Block',
      description: 'Insert a parametric GB/T 14689 / ISO 5457 sheet border (A0-A4 landscape/portrait) with editable title block ATTRIB fields.',
      inputSchema: {
        paper_size: z.enum(['A0', 'A1', 'A2', 'A3', 'A4']).optional(),
        orientation: z.enum(['landscape', 'portrait']).optional(),
        standard: z.enum(['GB', 'ISO']).optional(),
        space: spaceOpt,
        scale: z.number().positive().optional(),
        origin: pointOpt.optional(),
        layer: z.string().min(1).optional(),
        text_style: z.string().min(1).optional(),
        fields: z.record(z.string(), z.union([z.string(), z.number()])).optional()
          .describe('Keys: DRAWING_TITLE, DRAWING_NO, MATERIAL, SCALE, DESIGNER, CHECKER, DATE, COMPANY, SHEET, MASS, REMARKS.'),
        pid: pidOpt,
      },
      annotations: { openWorldHint: false },
    },
    async ({ pid, ...params }) => {
      try { return jsonResponse(await bridge.call('create_title_block', params, { pid })) }
      catch (err) { return errorResponse(err) }
    },
  )

  server.registerTool(
    'autocad_manage_layouts',
    {
      title: 'Manage PaperSpace Layouts',
      description: 'List, create, activate, rename, delete PaperSpace layouts, or configure mm paper size and PDF plotter setup.',
      inputSchema: {
        action: z.enum(['list', 'create', 'activate', 'rename', 'delete', 'configure_page_setup']),
        name: z.string().min(1).optional(),
        new_name: z.string().min(1).optional(),
        paper_size: z.enum(['A0', 'A1', 'A2', 'A3', 'A4']).optional(),
        orientation: z.enum(['landscape', 'portrait']).optional(),
        plot_device: z.string().min(1).optional(),
        activate: z.boolean().optional(),
        pid: pidOpt,
      },
      annotations: { openWorldHint: false },
    },
    async ({ pid, ...params }) => {
      try { return jsonResponse(await bridge.call('manage_layouts', params, { pid })) }
      catch (err) { return errorResponse(err) }
    },
  )

  server.registerTool(
    'autocad_manage_viewports',
    {
      title: 'Manage Layout Viewports',
      description: 'List, create, update, or delete PaperSpace viewports with exact engineering scale ("1:50", "1:100") or auto_fit_extents and lock.',
      inputSchema: {
        action: z.enum(['list', 'create', 'update', 'delete']),
        layout: z.string().min(1).optional(),
        handle: z.string().min(1).optional(),
        paper_center: pointOpt.optional(),
        paper_width: z.number().positive().optional(),
        paper_height: z.number().positive().optional(),
        view_center: point2d.optional(),
        scale: z.union([z.string().min(1), z.number().positive()]).optional(),
        auto_fit_extents: z.boolean().optional(),
        locked: z.boolean().optional(),
        layer: z.string().min(1).optional(),
        pid: pidOpt,
      },
      annotations: { openWorldHint: false },
    },
    async ({ pid, ...params }) => {
      try { return jsonResponse(await bridge.call('manage_viewports', params, { pid })) }
      catch (err) { return errorResponse(err) }
    },
  )

  server.registerTool(
    'autocad_plot_pdf',
    {
      title: 'Plot Native PDF / PNG',
      description: 'Headless-safe native PlotEngine export of ModelSpace (extents/window), one layout, or all_layouts to verified PDF or PNG.',
      inputSchema: {
        target: z.enum(['model', 'layout', 'all_layouts']).optional(),
        output_path: z.string().min(1).describe('Output file path (or directory for all_layouts).'),
        layout_name: z.string().min(1).optional(),
        paper_size: z.enum(['A0', 'A1', 'A2', 'A3', 'A4']).optional(),
        orientation: z.enum(['landscape', 'portrait']).optional(),
        format: z.enum(['pdf', 'png']).optional(),
        plot_device: z.string().min(1).optional(),
        style_sheet: z.string().min(1).optional().describe('Plot style table e.g. monochrome.ctb.'),
        window: windowSchema.optional(),
        pid: pidOpt,
      },
      annotations: { openWorldHint: false },
    },
    async ({ pid, ...params }) => {
      try { return jsonResponse(await bridge.call('plot_pdf', params, { pid })) }
      catch (err) { return errorResponse(err) }
    },
  )
}
