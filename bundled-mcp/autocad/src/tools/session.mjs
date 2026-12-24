import { z } from 'zod'
import { errorResponse, jsonResponse } from '../bridge.mjs'
import { runHeadlessBatch } from '../core-console.mjs'
import { pidOpt } from '../schemas.mjs'

export function registerSessionTools(server, bridge, deps = {}) {
  const batchRunner = deps.runHeadlessBatch || runHeadlessBatch

  server.registerTool(
    'autocad_instances',
    {
      title: 'List AutoCAD Instances',
      description: 'Discover running AutoCAD named-pipe bridge instances (PIDs) and installed acad.exe executables.',
      inputSchema: {},
      annotations: { readOnlyHint: true, openWorldHint: false },
    },
    async () => {
      try {
        const [instances, executables] = await Promise.all([bridge.listInstances(), bridge.discoverExecutables()])
        return jsonResponse({ instances, count: instances.length, executables })
      } catch (err) { return errorResponse(err) }
    },
  )

  server.registerTool(
    'autocad_ensure_ready',
    {
      title: 'Ensure AutoCAD Ready',
      description: 'Verify live AutoCAD bridge v1.0.0 connectivity, or optionally auto-launch acad.exe and wait for the bridge pipe.',
      inputSchema: {
        auto_launch: z.boolean().optional().describe('Launch acad.exe when no running bridge is found (default true).'),
        file_path: z.string().min(1).optional().describe('Optional DWG/DWT to open on launch.'),
        timeout_ms: z.number().int().min(5000).max(180000).optional(),
        pid: pidOpt,
      },
      annotations: { openWorldHint: false },
    },
    async (args) => {
      try { return jsonResponse(await bridge.ensureReady(args)) }
      catch (err) { return errorResponse(err) }
    },
  )

  server.registerTool(
    'autocad_status',
    {
      title: 'AutoCAD Status',
      description: 'Read active document name, path, units, bridge version, current layer/styles, layouts, extents, and entity counts.',
      inputSchema: { pid: pidOpt },
      annotations: { readOnlyHint: true, openWorldHint: false },
    },
    async ({ pid }) => {
      try { return jsonResponse(await bridge.call('status', {}, { pid })) }
      catch (err) { return errorResponse(err) }
    },
  )

  server.registerTool(
    'autocad_document_manage',
    {
      title: 'Manage Documents & View',
      description: 'List open drawings, create a new drawing, open/activate a DWG, set drawing units, zoom extents, regen, or undo.',
      inputSchema: {
        action: z.enum(['list', 'new', 'open', 'activate', 'set_units', 'zoom_extents', 'regen', 'undo']),
        path: z.string().min(1).optional(),
        name: z.string().min(1).optional(),
        template: z.string().min(1).optional(),
        units: z.enum(['mm', 'cm', 'm', 'in', 'ft', 'unitless']).optional(),
        read_only: z.boolean().optional(),
        steps: z.number().int().min(1).max(20).optional(),
        pid: pidOpt,
      },
      annotations: { openWorldHint: false },
    },
    async ({ pid, ...params }) => {
      try { return jsonResponse(await bridge.call('document_manage', params, { pid })) }
      catch (err) { return errorResponse(err) }
    },
  )

  server.registerTool(
    'autocad_save_copy',
    {
      title: 'Save DWG / Export DXF Copy',
      description: 'Save a safe copy of the active drawing as .dwg or export .dxf (refuses overwrite unless overwrite=true).',
      inputSchema: {
        path: z.string().min(1).describe('Output .dwg or .dxf file path.'),
        format: z.enum(['dwg', 'dxf']).optional(),
        dwg_version: z.enum(['current', '2018', '2013', '2010', '2007']).optional(),
        overwrite: z.boolean().optional(),
        pid: pidOpt,
      },
      annotations: { openWorldHint: false },
    },
    async ({ pid, ...params }) => {
      try { return jsonResponse(await bridge.call('save_copy', params, { pid })) }
      catch (err) { return errorResponse(err) }
    },
  )

  server.registerTool(
    'autocad_batch_process',
    {
      title: 'Headless Batch Process (accoreconsole)',
      description: 'Run audit, quantity takeoff, PDF plotting, DXF export, or purge/cleanup on closed .dwg files without opening AutoCAD GUI.',
      inputSchema: {
        operation: z.enum(['audit', 'takeoff', 'plot_pdf', 'export_dxf', 'purge']),
        input_files: z.array(z.string().min(1)).optional(),
        input_dir: z.string().min(1).optional(),
        output_dir: z.string().min(1).optional(),
        paper_size: z.enum(['A0', 'A1', 'A2', 'A3', 'A4']).optional(),
        orientation: z.enum(['landscape', 'portrait']).optional(),
        timeout_ms: z.number().int().min(15000).max(300000).optional(),
      },
      annotations: { openWorldHint: false },
    },
    async (args) => {
      try { return jsonResponse(await batchRunner(args)) }
      catch (err) { return errorResponse(err) }
    },
  )
}
