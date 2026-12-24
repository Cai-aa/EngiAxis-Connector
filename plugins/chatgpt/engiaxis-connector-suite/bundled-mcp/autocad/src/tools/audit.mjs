import { mkdirSync, writeFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { z } from 'zod'
import { errorResponse, jsonResponse } from '../bridge.mjs'
import { pidOpt, pointOpt, spaceOpt } from '../schemas.mjs'

function csvEscape(value) {
  const s = String(value ?? '')
  return /[",\r\n]/.test(s) ? `"${s.replaceAll('"', '""')}"` : s
}

export function formatTakeoffCsv(data) {
  const lines = ['Category,Name,Layer,Count,Length_m,Area_m2,Attributes']
  for (const l of (data.layers || [])) {
    lines.push(['Layer', l.layer, l.layer, l.entity_count, l.total_length_m, l.total_area_m2, ''].map(csvEscape).join(','))
  }
  for (const r of (data.rooms || [])) {
    lines.push(['Room', r.label, r.layer, 1, '', r.area_m2, ''].map(csvEscape).join(','))
  }
  for (const b of (data.block_bom || [])) {
    const attrStr = Object.entries(b.attributes || {}).map(([k, v]) => `${k}=${v}`).join('; ')
    lines.push(['Block', b.block_name, b.layer, b.count, '', '', attrStr].map(csvEscape).join(','))
  }
  return '\uFEFF' + lines.join('\r\n') + '\r\n'
}

export function formatTakeoffMarkdown(data) {
  const lines = [
    `# AutoCAD Quantity Takeoff & BOM (${data.units || 'mm'})`,
    '',
    '## Layer Summary',
    '| Layer | Entities | Length (m) | Area (m²) |',
    '| --- | ---: | ---: | ---: |',
    ...(data.layers || []).map(l => `| ${l.layer} | ${l.entity_count} | ${l.total_length_m} | ${l.total_area_m2} |`),
    '',
  ]
  if ((data.rooms || []).length > 0) {
    lines.push('## Room / Closed Area Schedule', '| Label | Layer | Area (m²) |', '| --- | --- | ---: |')
    for (const r of data.rooms) lines.push(`| ${r.label} | ${r.layer} | ${r.area_m2} |`)
    lines.push('')
  }
  if ((data.block_bom || []).length > 0) {
    lines.push('## Block & Attribute BOM', '| Block | Layer | Qty | Attributes |', '| --- | --- | ---: | --- |')
    for (const b of data.block_bom) {
      const attrStr = Object.entries(b.attributes || {}).map(([k, v]) => `${k}=${v}`).join('; ')
      lines.push(`| ${b.block_name} | ${b.layer} | ${b.count} | ${attrStr} |`)
    }
    lines.push('')
  }
  return lines.join('\n')
}

export function registerAuditTools(server, bridge) {
  server.registerTool(
    'autocad_audit_drawing',
    {
      title: '8-Rule Drawing QA Audit',
      description: 'Read-only health check scoring 0-100 across zero-length lines, duplicates, layer 0/Defpoints, non-ByLayer overrides, open contours, purge candidates, xrefs, and text height outliers.',
      inputSchema: {
        tolerance: z.number().positive().optional(),
        closed_layers: z.array(z.string().min(1)).optional(),
        pid: pidOpt,
      },
      annotations: { readOnlyHint: true, openWorldHint: false },
    },
    async ({ pid, ...params }) => {
      try { return jsonResponse(await bridge.call('audit_drawing', params, { pid })) }
      catch (err) { return errorResponse(err) }
    },
  )

  server.registerTool(
    'autocad_cleanup_drawing',
    {
      title: 'Safe Drawing Cleanup & Purge',
      description: 'Remove zero-length/duplicate entities, purge unused symbols, and optionally reset ByLayer. Defaults to dry_run=true; requires dry_run=false and confirm=true.',
      inputSchema: {
        dry_run: z.boolean().optional(),
        confirm: z.boolean().optional(),
        remove_zero_length: z.boolean().optional(),
        remove_duplicates: z.boolean().optional(),
        purge_unused: z.boolean().optional(),
        reset_bylayer: z.boolean().optional(),
        tolerance: z.number().positive().optional(),
        pid: pidOpt,
      },
      annotations: { destructiveHint: true, openWorldHint: false },
    },
    async ({ pid, ...params }) => {
      try { return jsonResponse(await bridge.call('cleanup_drawing', params, { pid })) }
      catch (err) { return errorResponse(err) }
    },
  )

  server.registerTool(
    'autocad_quantity_takeoff',
    {
      title: 'Quantity Takeoff & Block BOM',
      description: 'Aggregate lengths & closed areas by layer, detect room labels inside closed polylines, count block+attribute BOMs, and optionally insert a drawing table or export CSV/JSON/Markdown.',
      inputSchema: {
        space: spaceOpt,
        insert_table_at: pointOpt.optional(),
        export_path: z.string().min(1).optional(),
        export_format: z.enum(['csv', 'json', 'md']).optional(),
        pid: pidOpt,
      },
      annotations: { openWorldHint: false },
    },
    async ({ pid, export_path, export_format, ...params }) => {
      try {
        const res = await bridge.call('quantity_takeoff', params, { pid })
        if (export_path) {
          const full = resolve(export_path)
          const fmt = export_format || (full.toLowerCase().endsWith('.json') ? 'json' : full.toLowerCase().endsWith('.md') ? 'md' : 'csv')
          const content = fmt === 'json' ? JSON.stringify(res, null, 2) : fmt === 'md' ? formatTakeoffMarkdown(res) : formatTakeoffCsv(res)
          mkdirSync(dirname(full), { recursive: true })
          writeFileSync(full, content, 'utf8')
          res.exported_file = { path: full, format: fmt, bytes: Buffer.byteLength(content, 'utf8') }
        }
        return jsonResponse(res)
      } catch (err) { return errorResponse(err) }
    },
  )
}
