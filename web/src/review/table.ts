// 把网关返回的 JSON 按字段白名单拍成表格文本（ZS-172）。纯函数，检查脚本直接用 node 跑。
// 只取 fields 里列出的键：返回里多出来的字段（包括个股名单）不会进提示词。
// 只看数据部分（data 或 rows），不看外层信封；同一组字段的行拼成一张表，字段组不同的分开成几张表。

type Row = Record<string, unknown>
const DATE_KEYS = ['trade_date', 'data_date', 'date', 'as_of', 'period']

function collect(node: unknown, fields: Set<string>, out: Row[], seen: Set<unknown>) {
  if (!node || typeof node !== 'object' || seen.has(node)) return
  seen.add(node)
  if (Array.isArray(node)) { node.forEach((x) => collect(x, fields, out, seen)); return }
  const obj = node as Row
  const row: Row = {}
  for (const k of Object.keys(obj)) if (fields.has(k) && obj[k] !== undefined) row[k] = obj[k]
  if (Object.values(row).some((v) => v !== null && v !== '')) out.push(row)   // 全是空值的行不算
  for (const [k, v] of Object.entries(obj)) if (!fields.has(k) && v && typeof v === 'object') collect(v, fields, out, seen)
}

// 网关里比率常写成 { value, numerator, denominator }：表里只写 value
const cell = (v: unknown): string => (v === null || v === undefined ? '—'
  : typeof v === 'object' && !Array.isArray(v) && 'value' in v ? cell((v as Row).value)
  : typeof v === 'object' ? JSON.stringify(v) : String(v))

function table(rows: Row[], cols: string[], maxRows: number): string {
  const shown = rows.slice(-maxRows)   // 序列按日期升序：留最近的
  const lines = [`| ${cols.join(' | ')} |`, `| ${cols.map(() => '---').join(' | ')} |`,
    ...shown.map((r) => `| ${cols.map((c) => cell(r[c])).join(' | ')} |`)]
  if (rows.length > shown.length) lines.push(`（共 ${rows.length} 行，只列最近 ${shown.length} 行）`)
  return lines.join('\n')
}

/** 返回 { text, date, rows }；没有任何命中字段时 rows=0 */
export function toTable(body: unknown, fields: string[], maxRows = 30): { text: string; date: string | null; rows: number } {
  const top = body && typeof body === 'object' ? (body as Row) : {}
  const root = Array.isArray(top.rows) ? top.rows : top.data !== undefined ? top.data : body
  const out: Row[] = []
  collect(root, new Set(fields), out, new Set())
  // 按字段组分表：例如参与度里股债收益差、估值、衍生品各是一组
  const groups = new Map<string, Row[]>()
  for (const r of out) {
    const sig = fields.filter((f) => f in r).join(',')
    groups.set(sig, [...(groups.get(sig) ?? []), r])
  }
  const text = [...groups].map(([sig, rows]) => table(rows, sig.split(','), maxRows)).join('\n\n')
  let date: string | null = null
  const data = top.data && typeof top.data === 'object' && !Array.isArray(top.data) ? (top.data as Row) : {}
  for (const src of [top, data]) for (const k of DATE_KEYS) if (!date && typeof src[k] === 'string') date = src[k] as string
  if (!date) {
    // 只认 YYYY-MM-DD：宏观的所属期（2026-10、2026Q3）不当数据日期，各行自己的所属期列照常显示
    const ds = out.flatMap((r) => DATE_KEYS.map((k) => r[k]).filter((v): v is string => typeof v === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(v)))
    date = ds.length ? ds.sort().at(-1)! : null
  }
  return { text, date, rows: out.length }
}
