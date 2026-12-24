const ACI_HEX = {
  1: '#e53935',
  2: '#fdd835',
  3: '#43a047',
  4: '#00acc1',
  5: '#1e88e5',
  6: '#d81b60',
  7: '#e6edf3',
  8: '#8b949e',
  9: '#b1bac4',
  30: '#fb8c00',
}

function escapeXml(text) {
  return String(text ?? '')
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
}

function resolveColor(ent, layerColors, dark) {
  const raw = String(ent.color || 'bylayer').toLowerCase()
  let c = raw
  if (raw === 'bylayer' || raw === 'byblock') {
    c = String(layerColors.get(ent.layer) || '7').toLowerCase()
  }
  if (/^#[0-9a-f]{6}$/i.test(c)) return c
  const idx = Number.parseInt(c, 10)
  if (idx === 7) return dark ? '#e6edf3' : '#1f2328'
  if (ACI_HEX[idx]) return ACI_HEX[idx]
  return dark ? '#d0d7de' : '#24292f'
}

function bulgeSegmentPath(p1, p2, bulge) {
  if (!bulge || Math.abs(bulge) < 1e-6) {
    return `L ${p2[0].toFixed(3)} ${(-p2[1]).toFixed(3)}`
  }
  const dx = p2[0] - p1[0]
  const dy = p2[1] - p1[1]
  const chord = Math.hypot(dx, dy)
  if (chord < 1e-6) return `L ${p2[0].toFixed(3)} ${(-p2[1]).toFixed(3)}`
  const theta = 4 * Math.atan(bulge)
  const sinHalf = Math.sin(Math.abs(theta) / 2)
  const r = chord / (2 * sinHalf)
  const largeArc = Math.abs(theta) > Math.PI ? 1 : 0
  // Y is negated in SVG, so CCW in CAD (+bulge) renders as sweep=0
  const sweep = bulge > 0 ? 0 : 1
  return `A ${r.toFixed(3)} ${r.toFixed(3)} 0 ${largeArc} ${sweep} ${p2[0].toFixed(3)} ${(-p2[1]).toFixed(3)}`
}

export function renderEntitiesToSvg(entities, options = {}) {
  const width = options.width || 1200
  const height = options.height || 800
  const dark = options.theme !== 'light'
  const bg = dark ? '#0d1117' : '#ffffff'
  const gridColor = dark ? '#21262d' : '#eaeef2'
  const layerColors = new Map()
  for (const l of (options.layers || [])) {
    if (l && l.name) layerColors.set(l.name, l.color)
  }

  let minX = Infinity
  let minY = Infinity
  let maxX = -Infinity
  let maxY = -Infinity
  const expand = (x, y) => {
    if (!Number.isFinite(x) || !Number.isFinite(y)) return
    minX = Math.min(minX, x)
    minY = Math.min(minY, y)
    maxX = Math.max(maxX, x)
    maxY = Math.max(maxY, y)
  }

  for (const e of entities) {
    if (e.bounds) {
      expand(e.bounds.min[0], e.bounds.min[1])
      expand(e.bounds.max[0], e.bounds.max[1])
    } else if (e.start && e.end) {
      expand(e.start[0], e.start[1]); expand(e.end[0], e.end[1])
    } else if (e.center && e.radius) {
      expand(e.center[0] - e.radius, e.center[1] - e.radius)
      expand(e.center[0] + e.radius, e.center[1] + e.radius)
    } else if (e.points) {
      for (const p of e.points) expand(p[0], p[1])
    } else if (e.position) {
      expand(e.position[0], e.position[1])
    }
  }

  if (!Number.isFinite(minX)) {
    minX = 0; minY = 0; maxX = 100; maxY = 100
  }
  const spanX = Math.max(maxX - minX, 1)
  const spanY = Math.max(maxY - minY, 1)
  const pad = Math.max(spanX, spanY) * 0.08
  const vx = minX - pad
  const vy = -(maxY + pad)
  const vw = spanX + pad * 2
  const vh = spanY + pad * 2
  const strokeW = Math.max(vw, vh) * 0.0018

  const shapes = []
  for (const e of entities) {
    const stroke = resolveColor(e, layerColors, dark)
    const lt = String(e.linetype || '').toUpperCase()
    const dash = lt.includes('CENTER') || lt.includes('PHANTOM')
      ? ` stroke-dasharray="${(strokeW * 8).toFixed(3)} ${(strokeW * 2.5).toFixed(3)} ${(strokeW * 1.5).toFixed(3)} ${(strokeW * 2.5).toFixed(3)}"`
      : lt.includes('DASH') || lt.includes('HIDDEN')
        ? ` stroke-dasharray="${(strokeW * 4).toFixed(3)} ${(strokeW * 2.5).toFixed(3)}"`
        : ''

    if (e.type === 'Line' && e.start && e.end) {
      shapes.push(`<line x1="${e.start[0]}" y1="${-e.start[1]}" x2="${e.end[0]}" y2="${-e.end[1]}" stroke="${stroke}" stroke-width="${strokeW}"${dash}/>`)
    } else if (e.type === 'Circle' && e.center && e.radius) {
      shapes.push(`<circle cx="${e.center[0]}" cy="${-e.center[1]}" r="${e.radius}" fill="none" stroke="${stroke}" stroke-width="${strokeW}"${dash}/>`)
    } else if (e.type === 'Arc' && e.center && e.radius) {
      const a1 = (e.start_angle_deg || 0) * Math.PI / 180
      const a2 = (e.end_angle_deg || 0) * Math.PI / 180
      const x1 = e.center[0] + e.radius * Math.cos(a1)
      const y1 = e.center[1] + e.radius * Math.sin(a1)
      const x2 = e.center[0] + e.radius * Math.cos(a2)
      const y2 = e.center[1] + e.radius * Math.sin(a2)
      let sweepRad = a2 - a1
      while (sweepRad < 0) sweepRad += Math.PI * 2
      const large = sweepRad > Math.PI ? 1 : 0
      shapes.push(`<path d="M ${x1.toFixed(3)} ${(-y1).toFixed(3)} A ${e.radius} ${e.radius} 0 ${large} 0 ${x2.toFixed(3)} ${(-y2).toFixed(3)}" fill="none" stroke="${stroke}" stroke-width="${strokeW}"${dash}/>`)
    } else if (e.type === 'Ellipse' && e.center && e.major_radius && e.minor_radius) {
      const rot = e.major_axis ? -Math.atan2(e.major_axis[1], e.major_axis[0]) * 180 / Math.PI : 0
      shapes.push(`<ellipse cx="${e.center[0]}" cy="${-e.center[1]}" rx="${e.major_radius}" ry="${e.minor_radius}" transform="rotate(${rot.toFixed(2)} ${e.center[0]} ${-e.center[1]})" fill="none" stroke="${stroke}" stroke-width="${strokeW}"/>`)
    } else if (e.type === 'Polyline' && Array.isArray(e.points) && e.points.length >= 2) {
      const pts = e.points
      const bulges = e.bulges || []
      let d = `M ${pts[0][0].toFixed(3)} ${(-pts[0][1]).toFixed(3)}`
      for (let i = 0; i < pts.length - 1; i++) {
        d += ` ${bulgeSegmentPath(pts[i], pts[i + 1], bulges[i] || 0)}`
      }
      if (e.closed) {
        d += ` ${bulgeSegmentPath(pts[pts.length - 1], pts[0], bulges[pts.length - 1] || 0)} Z`
      }
      shapes.push(`<path d="${d}" fill="none" stroke="${stroke}" stroke-width="${strokeW}"${dash}/>`)
    } else if ((e.type === 'DBText' || e.type === 'MText') && e.position && e.text) {
      const fs = Math.max(e.height || strokeW * 6, strokeW * 4)
      shapes.push(`<text x="${e.position[0]}" y="${-e.position[1]}" fill="${stroke}" font-size="${fs.toFixed(3)}" font-family="Microsoft YaHei, SimSun, Arial, sans-serif">${escapeXml(e.text)}</text>`)
    } else if (e.point1 && e.point2 && e.dim_line_point) {
      shapes.push(`<line x1="${e.point1[0]}" y1="${-e.dim_line_point[1]}" x2="${e.point2[0]}" y2="${-e.dim_line_point[1]}" stroke="${stroke}" stroke-width="${strokeW * 0.7}"/>`)
      const mx = (e.point1[0] + e.point2[0]) / 2
      const my = -e.dim_line_point[1]
      const label = e.text_override || (e.measurement !== undefined ? Number(e.measurement).toFixed(2) : '')
      if (label) {
        shapes.push(`<text x="${mx}" y="${my - strokeW * 2}" fill="${stroke}" font-size="${(strokeW * 7).toFixed(3)}" text-anchor="middle" font-family="Arial, sans-serif">${escapeXml(label)}</text>`)
      }
    } else if (e.bounds) {
      const bx = e.bounds.min[0]
      const by = -e.bounds.max[1]
      const bw = Math.max(e.bounds.max[0] - e.bounds.min[0], strokeW)
      const bh = Math.max(e.bounds.max[1] - e.bounds.min[1], strokeW)
      shapes.push(`<rect x="${bx}" y="${by}" width="${bw}" height="${bh}" fill="${e.type === 'Hatch' ? stroke : 'none'}" fill-opacity="${e.type === 'Hatch' ? '0.16' : '0'}" stroke="${stroke}" stroke-width="${strokeW * 0.6}" stroke-dasharray="${(strokeW * 2).toFixed(3)} ${(strokeW * 2).toFixed(3)}"/>`)
    }
  }

  return [
    `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="${vx.toFixed(3)} ${vy.toFixed(3)} ${vw.toFixed(3)} ${vh.toFixed(3)}" style="background:${bg}">`,
    `<rect x="${vx.toFixed(3)}" y="${vy.toFixed(3)}" width="${vw.toFixed(3)}" height="${vh.toFixed(3)}" fill="${bg}" stroke="${gridColor}" stroke-width="${strokeW * 0.5}"/>`,
    ...shapes,
    `</svg>`,
    '',
  ].join('\n')
}
