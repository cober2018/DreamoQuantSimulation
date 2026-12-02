// 所有请求走同源 /api；上游错误也返回信封，交给页面框架渲染错误态
import { authedFetch } from './auth'

export interface Envelope {
  status?: string
  data?: any
  gaps?: { item?: string; reason?: string }[]
  sources?: any[]
  content_ids?: string[]
  trade_date?: string
  latest_available_date?: string
  data_mode?: string
  detail?: string
  module_access?: Record<string, string>
  restricted?: string[]
  module_counts?: Record<string, [number, number]>
  restricted_modules?: { label: string; state?: string; open?: number; total?: number }[]
  [k: string]: any
}

/** 导出地址（ZS-141）：和 getModule 同样拼参数，交给 ExportButton 请求 /api/v1/export/<path> */
export function exportQuery(path: string, params: Record<string, string | undefined | null> = {}): string {
  const qs = new URLSearchParams(Object.entries(params).filter((e): e is [string, string] => e[1] !== undefined && e[1] !== null && e[1] !== ''))
  return `${path}${qs.toString() ? `?${qs}` : ''}`
}

export async function getModule(path: string, params: Record<string, string | undefined | null> = {}): Promise<Envelope> {
  const qs = new URLSearchParams(Object.entries(params).filter((e): e is [string, string] => e[1] !== undefined && e[1] !== null && e[1] !== ''))
  const url = `/api/v1/${path}${qs.toString() ? `?${qs}` : ''}`
  let resp: Response
  try {
    resp = await authedFetch(url)
  } catch {
    return { status: 'upstream_error', data: {}, gaps: [], sources: [], content_ids: [] }
  }
  let body: Envelope = {}
  try { body = await resp.json() } catch { /* 非 JSON 视为服务错误 */ }
  if (!resp.ok) {
    const status = resp.status === 401 ? 'unauthorized' : resp.status === 403 ? 'forbidden' : resp.status === 429 ? 'rate_limited'
      : resp.status === 502 ? 'upstream_error' : 'server_error'
    if (resp.status === 403 || resp.status === 429) body.detail = body.detail || (resp.status === 403 ? '当前账号权限不足' : '请求过于频繁')
    return { ...body, status, data: {}, gaps: [], sources: [], content_ids: [] }
  }
  return body
}

// 页面只展示中文数据名, 不暴露内部服务标识
export const SERVICE_NAMES: Record<string, string> = {
  'review-industry': '板块日表', 'review-market-sentiment': '市场情绪日表', 'review-theme': '题材日表',
  'review-forward-risk': '事件日历', 'review-limit-list-detail': '涨跌停明细', 'review-pools': '股票池统计',
  'review-daily': '市场日表',
}

type N = number | null | undefined
export const fmt = {
  pct(v: N, digits = 2) {
    if (v === null || v === undefined) return '—'
    const n = v * 100
    return `${n > 0 ? '+' : ''}${n.toFixed(digits)}%`
  },
  ratio(v: N, digits = 1) {
    return v === null || v === undefined ? '—' : `${(v * 100).toFixed(digits)}%`
  },
  num(v: N | string, digits = 2) {
    if (v === null || v === undefined || v === '') return '—'
    const n = Number(v)
    return Number.isFinite(n) ? n.toLocaleString('zh-CN', { maximumFractionDigits: digits }) : String(v)
  },
  signed(v: N, digits = 2) {
    if (v === null || v === undefined) return '—'
    return `${v > 0 ? '+' : ''}${Number(v).toFixed(digits)}`
  },
  signedPct(v: N, digits = 2) {
    return v === null || v === undefined ? '—' : `${v > 0 ? '+' : ''}${Number(v).toFixed(digits)}%`
  },
  dir(v: N): '' | 'rise' | 'fall' {
    if (v === null || v === undefined || v === 0) return ''
    return v > 0 ? 'rise' : 'fall'
  },
}
