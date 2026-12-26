import { execFile, spawn } from 'node:child_process'
import { existsSync, readdirSync, readFileSync } from 'node:fs'
import net from 'node:net'
import { dirname, join } from 'node:path'
import { promisify } from 'node:util'

const execFileAsync = promisify(execFile)

export const PIPE_PREFIX = 'CadAgentHub.AutoCAD.v1.'
export const MAX_MESSAGE_BYTES = 16 * 1024 * 1024
export const REQUIRED_BRIDGE_VERSION = '1.0.0'

export function parseSemver(v) {
  const m = /^(\d+)\.(\d+)\.(\d+)/.exec(String(v || '').trim())
  if (!m) return [0, 0, 0]
  return [Number(m[1]), Number(m[2]), Number(m[3])]
}

export function isVersionAtLeast(actual, minimum) {
  const a = parseSemver(actual)
  const b = parseSemver(minimum)
  for (let i = 0; i < 3; i++) {
    if (a[i] !== b[i]) return a[i] > b[i]
  }
  return true
}

export async function listPipeInstances() {
  if (process.platform !== 'win32') return []
  const parseNames = (names) => {
    const instances = []
    for (const name of names) {
      if (!name.startsWith(PIPE_PREFIX)) continue
      const pidStr = name.slice(PIPE_PREFIX.length)
      const pid = Number.parseInt(pidStr, 10)
      if (!Number.isInteger(pid) || pid <= 0) continue
      instances.push({ pid, pipe_name: name, pipe_path: `\\\\.\\pipe\\${name}` })
    }
    instances.sort((a, b) => a.pid - b.pid)
    return instances
  }
  try {
    const entries = readdirSync('\\\\.\\pipe\\')
    return parseNames(entries.map(s => String(s).trim()).filter(Boolean))
  } catch {
    // Fallback to PowerShell when direct Win32 pipe namespace enumeration is restricted.
  }
  try {
    const { stdout } = await execFileAsync(
      'powershell.exe',
      [
        '-NoProfile',
        '-NonInteractive',
        '-Command',
        `Get-ChildItem -Path '\\\\.\\pipe\\' -ErrorAction SilentlyContinue | Where-Object { $_.Name -like '${PIPE_PREFIX}*' } | Select-Object -ExpandProperty Name`,
      ],
      { timeout: 8000, windowsHide: true },
    )
    return parseNames(stdout.split(/\r?\n/).map(s => s.trim()).filter(Boolean))
  } catch {
    return []
  }
}

let cachedAutoCadExecutables = null

export async function discoverAutoCadExecutables({ forceRefresh = false } = {}) {
  if (process.platform !== 'win32') return []
  if (!forceRefresh && cachedAutoCadExecutables !== null) {
    return [...cachedAutoCadExecutables]
  }
  const found = new Set()
  const add = (p) => {
    if (p && typeof p === 'string') {
      const clean = p.trim().replace(/^"+|"+$/g, '')
      if (clean && existsSync(clean)) found.add(clean)
    }
  }
  if (process.env.AUTOCAD_EXE) add(process.env.AUTOCAD_EXE)
  if (process.env.AUTOCAD_DIR) add(join(process.env.AUTOCAD_DIR, 'acad.exe'))

  try {
    const { stdout } = await execFileAsync(
      'reg.exe',
      ['query', 'HKLM\\SOFTWARE\\Autodesk\\AutoCAD', '/s', '/v', 'AcadLocation', '/reg:64'],
      { timeout: 4000, windowsHide: true },
    )
    for (const line of stdout.split(/\r?\n/)) {
      const m = /^\s*AcadLocation\s+REG_(?:EXPAND_)?SZ\s+(.+?)\s*$/i.exec(line)
      if (m) add(join(m[1], 'acad.exe'))
    }
  } catch { /* ignore */ }

  const roots = ['C:\\Program Files\\Autodesk', 'D:\\Program Files\\Autodesk', 'D:\\Autodesk']
  for (const root of roots) {
    if (!existsSync(root)) continue
    try {
      for (const name of readdirSync(root)) {
        if (/autocad/i.test(name)) add(join(root, name, 'acad.exe'))
      }
    } catch { /* ignore */ }
  }

  cachedAutoCadExecutables = [...found].sort((a, b) => b.localeCompare(a, undefined, { numeric: true }))
  return [...cachedAutoCadExecutables]
}

export async function sendPipeRequest(pipePath, method, params = {}, timeoutMs = 60000) {
  return new Promise((resolve, reject) => {
    const socket = net.createConnection(pipePath)
    let settled = false
    let buffer = Buffer.alloc(0)
    let expectedLength = -1

    const finish = (err, val) => {
      if (settled) return
      settled = true
      clearTimeout(timer)
      try { socket.destroy() } catch { /* ignore */ }
      if (err) reject(err)
      else resolve(val)
    }

    const timer = setTimeout(() => {
      finish(new Error(`AutoCAD bridge timed out after ${timeoutMs}ms calling "${method}".`))
    }, timeoutMs)

    socket.on('error', (err) => {
      finish(new Error(`Failed to connect to AutoCAD named pipe (${pipePath}): ${err.message}`))
    })

    socket.on('connect', () => {
      const payload = Buffer.from(JSON.stringify({ method, params }), 'utf8')
      if (payload.length > MAX_MESSAGE_BYTES) {
        finish(new Error(`Request payload exceeds ${MAX_MESSAGE_BYTES} bytes.`))
        return
      }
      const header = Buffer.alloc(4)
      header.writeInt32LE(payload.length, 0)
      socket.write(Buffer.concat([header, payload]))
    })

    socket.on('data', (chunk) => {
      buffer = Buffer.concat([buffer, chunk])
      if (expectedLength < 0 && buffer.length >= 4) {
        expectedLength = buffer.readInt32LE(0)
        buffer = buffer.subarray(4)
        if (expectedLength <= 0 || expectedLength > MAX_MESSAGE_BYTES) {
          finish(new Error(`Invalid response frame length: ${expectedLength}`))
          return
        }
      }
      if (expectedLength >= 0 && buffer.length >= expectedLength) {
        const text = buffer.subarray(0, expectedLength).toString('utf8')
        try {
          const parsed = JSON.parse(text)
          if (parsed && parsed.ok === false) {
            const code = parsed.error?.code || 'bridge_error'
            const msg = parsed.error?.message || 'Unknown AutoCAD error'
            finish(new Error(`[${code}] ${msg}`))
            return
          }
          finish(null, parsed?.result ?? parsed)
        } catch (err) {
          finish(new Error(`Invalid JSON response from AutoCAD bridge: ${err.message}`))
        }
      }
    })

    socket.on('end', () => {
      if (!settled) {
        finish(new Error(`AutoCAD bridge closed connection before replying to "${method}".`))
      }
    })
  })
}

export function createAutoCadBridge(overrides = {}) {
  const discover = overrides.listPipeInstances || listPipeInstances
  const send = overrides.sendPipeRequest || sendPipeRequest
  const findExes = overrides.discoverAutoCadExecutables || discoverAutoCadExecutables
  const launchProcess = overrides.launchProcess || ((exe, args) => {
    const child = spawn(exe, args, { detached: true, stdio: 'ignore', windowsHide: false })
    child.unref()
  })

  let cachedPipe = null

  function isReconnectablePipeError(err) {
    const msg = err instanceof Error ? err.message : String(err)
    return /Failed to connect to AutoCAD named pipe|ENOENT|EPIPE|ECONNREFUSED|closed connection before replying/i.test(msg)
  }

  async function resolvePipe(pid, { forceRefresh = false } = {}) {
    if (!forceRefresh && cachedPipe && (!pid || cachedPipe.pid === pid)) {
      return { target: cachedPipe, fromCache: true }
    }
    const instances = await discover()
    if (instances.length === 0) {
      cachedPipe = null
      throw new Error(
        'No running AutoCAD MCP bridge pipe detected. Launch AutoCAD with EngiAxisAutoCADMCP.bundle installed (or run NETLOAD on AutoCAD.Agent.dll and run CADAGENTSTATUS / ENGIAXISAUTOCADSTATUS), or call autocad_ensure_ready(auto_launch=true).',
      )
    }
    let chosen
    if (pid) {
      chosen = instances.find(i => i.pid === pid)
      if (!chosen) {
        if (cachedPipe && cachedPipe.pid === pid) cachedPipe = null
        throw new Error(`AutoCAD instance PID ${pid} not found. Active PIDs: ${instances.map(i => i.pid).join(', ')}`)
      }
    } else {
      chosen = instances[0]
    }
    cachedPipe = chosen
    return { target: chosen, fromCache: false }
  }

  async function call(method, params = {}, options = {}) {
    const timeoutMs = options.timeoutMs || (
      ['plot_pdf', 'audit_drawing', 'cleanup_drawing', 'quantity_takeoff', 'save_copy'].includes(method) ? 120000 : 60000
    )
    const first = await resolvePipe(options.pid)
    try {
      return await send(first.target.pipe_path, method, params, timeoutMs)
    } catch (err) {
      if (!first.fromCache || !isReconnectablePipeError(err)) {
        if (isReconnectablePipeError(err)) cachedPipe = null
        throw err
      }
      cachedPipe = null
      const refreshed = await resolvePipe(options.pid, { forceRefresh: true })
      return send(refreshed.target.pipe_path, method, params, timeoutMs)
    }
  }

  async function ensureReady({ auto_launch = true, file_path, timeout_ms = 60000, pid } = {}) {
    const existing = await discover()
    if (existing.length > 0) {
      const target = pid ? existing.find(i => i.pid === pid) : existing[0]
      if (target) {
        try {
          const st = await send(target.pipe_path, 'status', {}, 15000)
          const bv = st?.bridge_version || '0.1.0'
          const compatible = isVersionAtLeast(bv, REQUIRED_BRIDGE_VERSION)
          return {
            ready: compatible,
            launched: false,
            pid: target.pid,
            pipe_name: target.pipe_name,
            bridge_version: bv,
            upgrade_required: !compatible,
            message: compatible
              ? `AutoCAD bridge v${bv} is ready on PID ${target.pid}.`
              : `AutoCAD PID ${target.pid} is running older bridge v${bv}. Restart AutoCAD so EngiAxisAutoCADMCP.bundle v${REQUIRED_BRIDGE_VERSION} loads cleanly.`,
            status: st,
          }
        } catch (err) {
          return {
            ready: false,
            launched: false,
            pid: target.pid,
            message: `AutoCAD pipe detected on PID ${target.pid}, but status failed: ${err.message}`,
          }
        }
      }
    }

    if (!auto_launch) {
      return {
        ready: false,
        launched: false,
        message: 'No running AutoCAD bridge found and auto_launch=false.',
      }
    }

    const exes = await findExes()
    if (exes.length === 0) {
      return {
        ready: false,
        launched: false,
        message: 'AutoCAD executable (acad.exe) was not found. Configure AUTOCAD_EXE or install AutoCAD 2019–2027.',
      }
    }
    const exe = exes[0]
    const args = file_path ? [file_path] : []
    launchProcess(exe, args)

    const deadline = Date.now() + Math.max(5000, timeout_ms)
    while (Date.now() < deadline) {
      await new Promise(r => setTimeout(r, 1500))
      const pipes = await discover()
      if (pipes.length > 0) {
        try {
          const st = await send(pipes[0].pipe_path, 'status', {}, 10000)
          return {
            ready: true,
            launched: true,
            executable: exe,
            pid: pipes[0].pid,
            bridge_version: st?.bridge_version || 'unknown',
            status: st,
          }
        } catch { /* still initializing */ }
      }
    }
    return {
      ready: false,
      launched: true,
      executable: exe,
      message: `Launched ${exe}, but named pipe did not respond within ${timeout_ms}ms. Ensure EngiAxisAutoCADMCP.bundle is installed and trust prompt (if any) is accepted.`,
    }
  }

  return {
    listInstances: discover,
    discoverExecutables: findExes,
    call,
    ensureReady,
  }
}

export function detectAutoCadNetCoreMajor(acadDir) {
  for (const cfg of ['acad.runtimeconfig.json', 'accoreconsole.runtimeconfig.json']) {
    const p = join(acadDir, cfg)
    if (!existsSync(p)) continue
    try {
      const txt = readFileSync(p, 'utf8')
      if (/"version"\s*:\s*"10\./i.test(txt) || /net10\.0/i.test(txt)) return '10'
      if (/"version"\s*:\s*"8\./i.test(txt) || /net8\.0/i.test(txt)) return '8'
    } catch { /* ignore */ }
  }
  return null
}

export function resolveAcadDirAndTfm(acadExe) {
  const acadDir = dirname(acadExe)
  const yearMatch = /(?:^|[^0-9])(20(?:19|2[0-7]))(?:[^0-9]|$)/.exec(acadDir)
  const year = yearMatch ? yearMatch[1] : '2024'
  let tfm = 'net48'
  if (year === '2019' || year === '2020') tfm = 'net47'
  else if (year === '2027') tfm = 'net10.0-windows'
  else if (year === '2025' || year === '2026') {
    const major = detectAutoCadNetCoreMajor(acadDir)
    tfm = major === '10' ? 'net10.0-windows' : 'net8.0-windows'
  }
  return { acadDir, year, tfm }
}

export function jsonResponse(payload) {
  return {
    content: [{ type: 'text', text: JSON.stringify(payload) }],
  }
}

export function errorResponse(err) {
  const msg = err instanceof Error ? err.message : String(err)
  return {
    isError: true,
    content: [{ type: 'text', text: JSON.stringify({ ok: false, error: msg }) }],
  }
}
