// 迷你走势图：把一串收盘价画成 SVG 折线，转成 data URI 给 <image> 用（小程序不支持内联 svg）。
// 只用 ASCII，自带 base64 编码，H5 和微信都能显示。
const B64 = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/'
function b64(s) {
  let out = ''
  for (let i = 0; i < s.length; i += 3) {
    const a = s.charCodeAt(i), b = s.charCodeAt(i + 1), c = s.charCodeAt(i + 2)
    const n = (a << 16) | ((b || 0) << 8) | (c || 0)
    out += B64[(n >> 18) & 63] + B64[(n >> 12) & 63] + (Number.isNaN(b) ? '=' : B64[(n >> 6) & 63]) + (Number.isNaN(c) ? '=' : B64[n & 63])
  }
  return out
}

export const RISE = '#d0342c'
export const FALL = '#1a8f4c'

// values：从旧到新；少于 2 个点返回空串（页面不显示走势图）
export function sparkUri(values, w = 120, h = 36) {
  const v = (values || []).map(Number).filter((x) => Number.isFinite(x))
  if (v.length < 2) return ''
  const lo = Math.min(...v), hi = Math.max(...v), span = hi - lo || 1, pad = 2
  const pts = v.map((x, i) => [(i / (v.length - 1)) * w, pad + (1 - (x - lo) / span) * (h - pad * 2)])
  const line = pts.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(' ')
  const color = v[v.length - 1] >= v[0] ? RISE : FALL
  const area = `0,${h} ${line} ${w},${h}`
  const [lx, ly] = pts[pts.length - 1]
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none">`
    + `<polygon points="${area}" fill="${color}" fill-opacity="0.10"/>`
    + `<polyline points="${line}" fill="none" stroke="${color}" stroke-width="1.6" stroke-linejoin="round" stroke-linecap="round"/>`
    + `<circle cx="${lx.toFixed(1)}" cy="${ly.toFixed(1)}" r="2.2" fill="${color}"/></svg>`
  return `data:image/svg+xml;base64,${b64(svg)}`
}

// 涨跌幅（单位已是 %）分档上色：0 档最浅，3 档最深；用于热力格子
export function heat(v) {
  if (v == null) return 'heat-na'
  const a = Math.abs(v), lvl = a < 0.5 ? 0 : a < 1.5 ? 1 : a < 3 ? 2 : 3
  return v === 0 ? 'heat-na' : `${v > 0 ? 'heat-r' : 'heat-f'}${lvl}`
}
