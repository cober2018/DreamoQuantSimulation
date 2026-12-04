// 首页演示数据导出（12-03）：从数据中台对外接口取最近 60 个交易日，写 src/intro/data/sample.json。
// 任何一天任何一项是空值就拒绝写入，列出缺的日期和字段（缺数留空、不补 0；演示数据要完整才换）。
// 用法（在有中台地址和 Key 的环境里跑，脚本只从环境变量读，不打印）：
//   INSIGHT_UPSTREAM_BASE_URL=... INSIGHT_UPSTREAM_API_KEY_FREE=... node scripts/export-intro-sample.mjs
//   加 --stdout：不写文件，把 JSON 打到标准输出（服务器上用服务自己的环境跑、结果拿回本地，见 web/src/intro/data/README.md）。
// 输出只有：标准输出 = sample.json 内容（--stdout）或一行结果；标准错误 = 缺数清单或一句出错原因。
// 不打印环境变量、请求地址、请求头；出错时只写服务名和 HTTP 状态或错误类型。
import { writeFileSync } from 'node:fs'

const BASE = (process.env.INSIGHT_UPSTREAM_BASE_URL || '').replace(/\/$/, '')
// 用 insight-free 账号的 Key：生产路由（规则 v1）四个等级都走这个账号，确定可用；INSIGHT_UPSTREAM_API_KEY 是旧 svip/review-* 的 Key，可能已失效（12-03）
const KEY = process.env.INSIGHT_UPSTREAM_API_KEY_FREE || ''
if (!BASE || !KEY) { console.error('需要环境变量 INSIGHT_UPSTREAM_BASE_URL、INSIGHT_UPSTREAM_API_KEY_FREE'); process.exit(2) }
const TO_STDOUT = process.argv.includes('--stdout')
const OUT = TO_STDOUT ? null : new URL('../src/intro/data/sample.json', import.meta.url).pathname
const N = 60
const TIERS = ['首板', '2连板', '3连板', '高板']   // 涨停数 = 前四档之和（与 README 一致）

async function rows(service, params) {
  const q = new URLSearchParams({ limit: '500', ...params })
  let r
  try {
    r = await fetch(`${BASE}/api/v1/data/apis/${service}/records?${q}`, { headers: { 'X-API-Key': KEY } })
  } catch (e) {
    throw new Error(`${service}/${params.view} 请求失败（${e?.cause?.code || e?.name || '网络错误'}）`)   // 不带地址
  }
  if (!r.ok) throw new Error(`${service}/${params.view} HTTP ${r.status}`)
  return (await r.json()).data.rows
}
const day = (x) => String(x || '').slice(0, 10)
const prevDay = (d) => new Date(Date.parse(d) - 86400000).toISOString().slice(0, 10)

try {
const part = await rows('public-market-participation', { view: 'history', sessions: String(N), fields: 'date,turnover' })
const breadth = await rows('public-market-participation', { view: 'breadth-history', sessions: String(N), fields: 'trade_date,up_count,down_count' })
// 股票池历史一次最多 20 个交易日：往前翻页，直到覆盖 60 天
const pool = new Map()
let end = 'latest'
for (let i = 0; i < 6 && pool.size < N; i++) {
  const got = await rows('public-limit-pool-structure', { view: 'history', sessions: '20', trade_date: end, fields: 'trade_date,tier_counts,broken_board_count,limit_down_count' })
  if (!got.length) break
  for (const r of got) pool.set(day(r.trade_date), r)
  end = prevDay(got.map((r) => day(r.trade_date)).sort()[0])
}

// 交易日 = 三个序列日期的并集，取最近 60 个
const turnover = new Map(part.map((r) => [day(r.date), r.turnover]))
const updown = new Map()
for (const r of breadth) if (!updown.has(day(r.trade_date))) updown.set(day(r.trade_date), r)
const dates = [...new Set([...turnover.keys(), ...updown.keys(), ...pool.keys()])].filter(Boolean).sort().slice(-N)
const num = (v) => (v == null || v === '' || Number.isNaN(Number(v)) ? null : Number(v))
const days = dates.map((d) => {
  const p = pool.get(d), b = updown.get(d)
  const tiers = Array.isArray(p?.tier_counts) ? p.tier_counts : null
  const limitUp = tiers ? tiers.filter((t) => TIERS.includes(t.tier)).reduce((n, t) => n + (num(t.count) ?? 0), 0) : null
  return { d, turnover: num(turnover.get(d)) == null ? null : Math.round(num(turnover.get(d)) / 100) * 100, up: num(b?.up_count), down: num(b?.down_count),
    limit_up: limitUp, limit_down: num(p?.limit_down_count), broken: num(p?.broken_board_count) }
})
const holes = days.flatMap((x) => Object.entries(x).filter(([, v]) => v == null).map(([k]) => `${x.d} ${k}`))
if (days.length < N) holes.unshift(`只有 ${days.length} 个交易日，不足 ${N}`)
if (holes.length) {
  console.error(`有空值，没有写入 sample.json（缺数不补 0，等中台补齐后再导出）：\n  ${holes.join('\n  ')}`)
  process.exit(1)
}
const today = new Date().toISOString().slice(0, 10)
const json = JSON.stringify({ note: `首页历史演示用的样例。来源：数据中台对外接口，导出日期 ${today}。更新方法见 web/src/intro/data/README.md。`, days }, null, 1) + '\n'
if (TO_STDOUT) process.stdout.write(json)
else writeFileSync(OUT, json)
console.error(`EXPORT OK: ${days.length} 个交易日（${days[0].d} 至 ${days.at(-1).d}），无空值`)
} catch (e) {
  console.error(`导出失败：${e instanceof Error ? e.message : '未知错误'}`)   // 只写原因，不打印堆栈和环境
  process.exit(1)
}
