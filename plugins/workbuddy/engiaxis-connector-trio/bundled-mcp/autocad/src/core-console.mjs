import { execFile } from 'node:child_process'
import { existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { basename, dirname, extname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { promisify } from 'node:util'
import { discoverAutoCadExecutables, resolveAcadDirAndTfm } from './bridge.mjs'

const execFileAsync = promisify(execFile)
const HERE = dirname(fileURLToPath(import.meta.url))
const ROOT = resolve(HERE, '..')

function findAgentDll(year, tfm) {
  const candidates = [
    join(ROOT, 'plugin', 'prebuilt', `${year}-${tfm}`, 'AutoCAD.Agent.dll'),
    join(ROOT, 'plugin', 'bin', 'Release', tfm, 'AutoCAD.Agent.dll'),
  ]
  if (process.env.APPDATA) {
    candidates.push(join(process.env.APPDATA, 'Autodesk', 'ApplicationPlugins', 'EngiAxisAutoCADMCP.bundle', 'Contents', 'AutoCAD.Agent.dll'))
  }
  const prebuiltRoot = join(ROOT, 'plugin', 'prebuilt')
  if (existsSync(prebuiltRoot)) {
    try {
      const entries = readdirSync(prebuiltRoot)
        .filter(n => n.toLowerCase().endsWith(`-${tfm}`.toLowerCase()))
        .sort((a, b) => b.localeCompare(a, undefined, { numeric: true }))
      for (const e of entries) candidates.push(join(prebuiltRoot, e, 'AutoCAD.Agent.dll'))
    } catch { /* ignore */ }
  }
  return candidates.find(p => existsSync(p))
}

export async function runHeadlessBatch({ operation, input_files = [], input_dir, output_dir, paper_size = 'A3', orientation = 'landscape', timeout_ms = 120000 }) {
  const exes = await discoverAutoCadExecutables()
  if (exes.length === 0) {
    throw new Error('AutoCAD installation not found for headless accoreconsole.exe batch processing.')
  }
  const { acadDir, year, tfm } = resolveAcadDirAndTfm(exes[0])
  const consoleExe = join(acadDir, 'accoreconsole.exe')
  if (!existsSync(consoleExe)) {
    throw new Error(`accoreconsole.exe not found at: ${consoleExe}`)
  }
  const dllPath = findAgentDll(year, tfm)
  if (!dllPath) {
    throw new Error(`Matching AutoCAD.Agent.dll not found for ${year}-${tfm}.`)
  }

  const files = [...input_files]
  if (input_dir && existsSync(input_dir)) {
    for (const entry of readdirSync(input_dir)) {
      if (extname(entry).toLowerCase() === '.dwg') files.push(join(input_dir, entry))
    }
  }
  const uniqueFiles = [...new Set(files.map(f => resolve(f)))].filter(f => existsSync(f))
  if (uniqueFiles.length === 0) {
    throw new Error('No existing .dwg input files provided for autocad_batch_process.')
  }

  const outDir = output_dir ? resolve(output_dir) : join(dirname(uniqueFiles[0]), 'autocad_batch_output')
  mkdirSync(outDir, { recursive: true })

  const results = []
  for (const dwgPath of uniqueFiles) {
    const stem = basename(dwgPath, extname(dwgPath))
    const work = mkdtempSync(join(tmpdir(), 'ea-acad-batch-'))
    const reqFile = join(work, 'req.json')
    const resFile = join(work, 'res.json')
    const scrFile = join(work, 'run.scr')

    let requestPayload
    if (operation === 'audit') {
      requestPayload = { method: 'audit_drawing', params: {} }
    } else if (operation === 'takeoff') {
      requestPayload = { method: 'quantity_takeoff', params: {} }
    } else if (operation === 'plot_pdf') {
      requestPayload = {
        method: 'plot_pdf',
        params: { target: 'model', output_path: join(outDir, `${stem}.pdf`), paper_size, orientation, format: 'pdf' },
      }
    } else if (operation === 'export_dxf') {
      requestPayload = {
        method: 'save_copy',
        params: { path: join(outDir, `${stem}.dxf`), format: 'dxf', overwrite: true },
      }
    } else if (operation === 'purge') {
      const cleaned = join(outDir, `${stem}_cleaned.dwg`)
      requestPayload = {
        operations: [
          { method: 'cleanup_drawing', params: { dry_run: false, confirm: true, remove_zero_length: true, remove_duplicates: true, purge_unused: true } },
          { method: 'save_copy', params: { path: cleaned, format: 'dwg', overwrite: true } },
        ],
      }
    } else {
      rmSync(work, { recursive: true, force: true })
      throw new Error(`Unsupported batch operation: ${operation}`)
    }

    writeFileSync(reqFile, JSON.stringify(requestPayload), 'utf8')
    const scr = [
      'SECURELOAD',
      '0',
      'NETLOAD',
      `"${dllPath}"`,
      'CADAGENTBATCH',
      'QUIT',
      'Y',
      '',
    ].join('\r\n')
    writeFileSync(scrFile, scr, 'utf8')

    try {
      await execFileAsync(
        consoleExe,
        ['/i', dwgPath, '/s', scrFile],
        {
          timeout: timeout_ms,
          windowsHide: true,
          env: {
            ...process.env,
            AUTOCAD_MCP_BATCH_REQUEST: reqFile,
            AUTOCAD_MCP_BATCH_RESPONSE: resFile,
          },
        },
      )
      if (!existsSync(resFile)) {
        results.push({ file: dwgPath, ok: false, error: 'accoreconsole.exe finished without writing response JSON.' })
      } else {
        const parsed = JSON.parse(readFileSync(resFile, 'utf8'))
        results.push({ file: dwgPath, ...parsed })
      }
    } catch (err) {
      results.push({ file: dwgPath, ok: false, error: err instanceof Error ? err.message : String(err) })
    } finally {
      rmSync(work, { recursive: true, force: true })
    }
  }

  return {
    operation,
    output_dir: outDir,
    autocad_console: consoleExe,
    dll_path: dllPath,
    processed: results.length,
    succeeded: results.filter(r => r.ok !== false).length,
    results,
  }
}
