// ZS-166 浏览器回归：图表悬停显示「日期 数值 单位」，缺数日显示「暂缺」。
// 由 2026-12-06_verify_zs166_chart_hover.py --e2e 调用（它负责生成夹具、起本地网关和 vite）；也可以单独跑：
//   node 2026-12-06_zs166_hover_e2e.mjs <base> <截图目录> <宽度> <playwright-core 路径>
// 夹具：60 个交易日截至 2026-09-09，2026-08-20 整天缺数（指数收盘、涨跌家数、成交额、涨停序列都没有这一天的值）
const [BASE = 'http://127.0.0.1:5193', OUT = '.', WIDTH = '1440', PW = '/Users/mshengran/xhs-analytics/node_modules/playwright-core/index.mjs'] = process.argv.slice(2)
const { webkit } = await import(PW)
const W = Number(WIDTH)
const GAP = '08-20'
const b = await webkit.launch()
const ctx = await b.newContext({ viewport: { width: W, height: 1000 } })
const p = await ctx.newPage()
const errors = []
p.on('pageerror', (e) => errors.push(String(e)))
p.on('response', (r) => { if (r.status() >= 400 && !r.url().endsWith('/auth/refresh')) errors.push(`${r.status()} ${r.url()}`) })
const results = []
const ok = (name, cond, info = '') => results.push([cond ? 'PASS' : 'FAIL', name, info])

async function hoverAt(loc, frac) {
  await loc.scrollIntoViewIfNeeded()
  const bb = await loc.boundingBox()
  await p.mouse.move(bb.x + 2, bb.y + bb.height / 2)
  await p.mouse.move(bb.x + bb.width * frac, bb.y + bb.height / 2, { steps: 4 })
  await p.waitForTimeout(150)
}
// 迷你线第 i 个点（共 n 个）的横向位置：左右各留 5px
const sparkFrac = (bb, i, n) => (5 + (i / (n - 1)) * (bb.width - 10)) / bb.width
const tipText = async () => (await p.locator('[data-hover-tip]').allInnerTexts()).join(' | ')

// ---------- 市场总览 ----------
await p.goto(`${BASE}/overview`, { waitUntil: 'networkidle' }); await p.waitForTimeout(2500)

const spark = p.locator('ul li span.cursor-crosshair').first()
if (await spark.count()) {
  await hoverAt(spark, 0.5)
  { const t = await tipText(); ok('总览 指数迷你线：悬停显示「日期 收盘 点位」', /^\d{2}-\d{2} 收盘 [\d,.]+$/.test(t), t) }
  { const bb = await spark.boundingBox(); await hoverAt(spark, sparkFrac(bb, 45, 60)) }
  { const t = await tipText(); ok('总览 指数迷你线：缺数日显示「暂缺」', t === `${GAP} 暂缺`, t) }
  await spark.locator('xpath=ancestor::div[contains(@class,"rounded")][1]').screenshot({ path: `${OUT}/ov-index-gap-${W}.png` })
  await p.mouse.move(5, 5); await p.waitForTimeout(100)
  ok('总览 指数迷你线：移开后标签消失', (await p.locator('[data-hover-tip]').count()) === 0)
} else ok('总览 指数迷你线存在', false)

const bars = p.locator('[aria-label="近 60 日两市成交额"]')
if (await bars.count()) {
  await hoverAt(bars, 0.97)
  { const t = await tipText(); ok('总览 成交额柱：悬停显示「日期 x 亿元」', /^\d{2}-\d{2} [\d,]+ 亿元( · 20 日均 [\d,]+ 亿元)?$/.test(t), t) }
  await hoverAt(bars, 45.5 / 60)
  { const t = await tipText(); ok('总览 成交额柱：缺数日显示「暂缺」', t === `${GAP} 暂缺`, t) }
  const tvCard = bars.locator('xpath=ancestor::div[contains(@class,"rounded")][1]')
  { const t = (await tvCard.innerText()).replace(/\s+/g, ' '); ok('总览 成交额卡：缺数日右上角写回看日期、大数字写「暂缺」', t.includes(`回看 2026-${GAP}`) && /两市成交额 回看 [\d-]+ 暂缺 上涨股成交/.test(t) && !/暂缺 亿元/.test(t), t.slice(0, 60)) }
  // 20 日均值线：缺数日那里断开，之后接着画到最后一根柱子（不能缺一天后面整段都没有）
  { const segs = await bars.locator('svg polyline').evaluateAll((ps) => ps.map((pl) => pl.getAttribute('points').trim().split(/\s+/).map((xy) => +xy.split(',')[0])))
    const after = segs.filter((xs) => xs[0] > (45.5 / 60) * 100)
    ok('总览 成交额卡：20 日均值线在缺数日断开，之后接着画到最后一天', segs.length === 2 && after.length === 1 && after[0][after[0].length - 1] > 98, JSON.stringify(segs.map((xs) => [xs[0], xs[xs.length - 1], xs.length]))) }
  await hoverAt(bars, 47.5 / 60)
  { const t = await tipText(); const c = (await tvCard.innerText()).replace(/\s+/g, ' ')
    ok('总览 成交额卡：缺数日之后的柱子有 20 日均值，大数字跟着换', / · 20 日均 [\d,]+ 亿元$/.test(t) && /回看 2026-08-24/.test(c) && !c.includes('暂缺'), `${t} / ${c.slice(0, 50)}`) }
  await hoverAt(bars, 45.5 / 60)
  await bars.locator('xpath=ancestor::div[contains(@class,"rounded")][1]').screenshot({ path: `${OUT}/ov-turnover-gap-${W}.png` })
} else ok('总览 成交额柱存在', false)

const breadth = p.locator('[aria-label^="上涨占比近"]').locator('xpath=..')
if (await breadth.count()) {
  const card = breadth.first().locator('xpath=ancestor::div[contains(@class,"rounded")][1]')
  await hoverAt(breadth.first(), 0.4)
  { const t = (await card.innerText()).replace(/\s+/g, ' '); ok('总览 涨跌家数：悬停显示「回看 日期」', /回看 \d{4}-\d{2}-\d{2}/.test(t), t.slice(0, 60)) }
  { const bb = await breadth.first().boundingBox(); await hoverAt(breadth.first(), sparkFrac(bb, 45, 60)) }
  { const t = (await card.innerText()).replace(/\s+/g, ' '); ok('总览 涨跌家数：缺数日三个数都写「暂缺」', t.includes(`回看 2026-${GAP}`) && (t.match(/暂缺/g) || []).length === 3, t.slice(0, 80)) }
  await card.screenshot({ path: `${OUT}/ov-breadth-gap-${W}.png` })
} else ok('总览 涨跌家数走势存在', false)

// 近 60 日回看的折线图：整天缺数时提示框写「日期 当日数据暂缺」（recharts 默认在这种日子不出提示框）
async function scanTooltip(match) {
  const w = p.locator('.recharts-wrapper').first(); await w.scrollIntoViewIfNeeded(); const bb = await w.boundingBox()
  const seen = []
  for (let x = bb.x + 50; x < bb.x + bb.width - 5; x += 2) {
    await p.mouse.move(x, bb.y + bb.height / 2); await p.waitForTimeout(40)
    const t = (await p.locator('.recharts-tooltip-wrapper').first().innerText().catch(() => '')).replace(/\s+/g, ' ').trim()
    if (t && seen[seen.length - 1] !== t) seen.push(t)
    if (match && t.startsWith(match)) return { hit: t, seen }
  }
  return { hit: null, seen }
}
{
  const { hit } = await scanTooltip(GAP)
  ok('总览 回看折线图（涨停）：缺数日提示框写「当日数据暂缺」', hit === `${GAP} 当日数据暂缺`, hit)
  { const t = (await p.locator('#review-h').locator('xpath=..').innerText()).replace(/\s+/g, ' ')
    ok('总览 回看四张卡：缺数日写「暂缺」，不带单位', /两市成交额 暂缺/.test(t) && /涨停 暂缺/.test(t) && !/亿元 暂缺|只 暂缺/.test(t), t.slice(0, 140)) }
  await p.locator('.recharts-wrapper').first().locator('xpath=ancestor::div[contains(@class,"rounded")][1]').screenshot({ path: `${OUT}/ov-review-gap-${W}.png` })
  await p.getByText('成交额 · 上涨占比').click(); await p.waitForTimeout(600)
  const { seen } = await scanTooltip(null)
  const gaps = seen.filter((t) => t.includes('暂缺'))
  ok('总览 回看折线图（成交额叠柱）：只有缺数日写「暂缺」，平常日子不多列空的那一段', gaps.length > 0 && gaps.every((t) => t.startsWith(GAP)) && seen.length > 40, `${seen.length} 天，暂缺：${gaps.join(' / ')}`)
}
await p.mouse.move(5, 5)

// ---------- 题材：两张卡联动，日期写在右上角，不浮标签 ----------
await p.goto(`${BASE}/themes`, { waitUntil: 'networkidle' }); await p.waitForTimeout(2500)
const ts = p.locator('[aria-label^="封板率近"]').locator('xpath=..')
if (await ts.count()) {
  await hoverAt(ts.first(), 0.5)
  const days = await p.locator('[data-tile-day]').allInnerTexts()
  ok('题材 封板率、最高连板：联动显示同一天的日期', days.length === 2 && /^\d{2}-\d{2}$/.test(days[0]) && days[0] === days[1], days.join(','))
  ok('题材 卡片上没有浮动标签挡住文字', (await p.locator('[data-hover-tip]').count()) === 0)
  await ts.first().locator('xpath=ancestor::div[contains(@class,"rounded-md")][1]').screenshot({ path: `${OUT}/themes-seal-${W}.png` })
} else ok('题材 封板率走势存在', false)

ok('页面没有报错、没有失败的请求', errors.length === 0, errors.slice(0, 3).join(' / '))
for (const r of results) console.log(r.join('  '))
await b.close()
process.exit(results.every((r) => r[0] === 'PASS') ? 0 : 1)
