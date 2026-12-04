// 公开页的静态正文（SEO2，12-04）：在 prerender-home.mjs 之后运行，给不执行 JS 的读取方（搜索引擎、大模型）看。
// 生成 dist/seo/{pricing,follow,terms,privacy,login}.html：都从 spa.html 出发，只改 head（独立 title、description、canonical）
// 和 #root 里的静态块（一个 H1 + 正文）；React 挂载时 createRoot 整块替换，和首页一样。nginx 对这 5 个地址先找这里的文件。
// 正文和页面用同一份源：src/legal/*.ts、src/intro/content.ts（用 vite 的 ssrLoadModule 读，别名和 TS 照常）；
// 价格页读 seo/pricing.json 快照（scripts/export-pricing-snapshot.mjs 导出），不联网。
// 登录页只给独立 title 和 noindex，#root 保持空，不进 sitemap。
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { createServer } from 'vite'
import { FULL_NAME, ORIGIN, PUBLIC_PAGES } from '../seo/site.mjs'

const root = new URL('..', import.meta.url).pathname
const dist = root + 'dist/'
const shell = readFileSync(dist + 'spa.html', 'utf8')
if (!shell.includes('<div id="root"></div>')) throw new Error('spa.html 里找不到空的 <div id="root"></div>')
const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;')

const vite = await createServer({ root, logLevel: 'error', server: { middlewareMode: true, hmr: false }, appType: 'custom', optimizeDeps: { noDiscovery: true } })
let terms, privacy, content
try {
  terms = (await vite.ssrLoadModule('/src/legal/terms.ts')).TERMS
  privacy = (await vite.ssrLoadModule('/src/legal/privacy.ts')).PRIVACY
  content = await vite.ssrLoadModule('/src/intro/content.ts')
} finally {
  await vite.close()
}
const pricing = JSON.parse(readFileSync(root + 'seo/pricing.json', 'utf8'))

const STYLE = 'max-width:46em;margin:0 auto;padding:40px 20px;font:16px/1.75 system-ui,sans-serif;color:#1f2328'
const H1 = 'font-size:32px;font-weight:400;margin:0 0 12px'
const H2 = 'font-size:17px;margin:22px 0 6px'
const nav = `<p style="font-size:14px"><a href="/">知数星耀首页</a> · <a href="/pricing">会员与价格</a> · <a href="/follow">关注知数Talk</a> · <a href="/terms">用户协议</a> · <a href="/privacy">隐私政策</a> · <a href="/login">登录</a></p>`

// 和 src/pages/Terms.tsx 的 fillService 同一规则：没配服务号时整句去掉服务号，只留邮箱
const serviceName = pricing.service_wechat || ''
const fill = (t) => t.replace('{SERVICE_WECHAT}', serviceName ? `通过微信服务号「${serviceName}」或` : '')
const block = (b) => {
  if (typeof b === 'string') return `<p>${esc(fill(b))}</p>`
  if ('list' in b) return `<ul>${b.list.map((t) => `<li>${esc(fill(t))}</li>`).join('')}</ul>`
  return `<table style="border-collapse:collapse;font-size:14px"><thead><tr>${b.table.head.map((h) => `<th style="text-align:left;padding:4px 8px">${esc(h)}</th>`).join('')}</tr></thead><tbody>${b.table.rows.map((r) => `<tr>${r.map((c) => `<td style="padding:4px 8px;vertical-align:top">${esc(c)}</td>`).join('')}</tr>`).join('')}</tbody></table>`
}
const legal = (doc) => `<h1 style="${H1}">${esc(doc.title)}</h1>
      <p style="font-size:14px;color:#59636e">${esc(doc.meta)}</p>
${doc.sections.map((s) => `      <section><h2 style="${H2}">${esc(s.h)}</h2>${s.body.map(block).join('')}</section>`).join('\n')}`

// 价格页：和 src/pages/Pricing.tsx 同样的内容和顺序（套餐、各等级能看什么、三条说明），金额用整数分拼
const yuan = (c) => `¥${Math.floor(c / 100).toLocaleString('zh-CN')}.${String(c % 100).padStart(2, '0')}`
const period = (d) => (d === 30 ? '/ 月（30 天）' : `/ ${d} 天`)
const yes = (b) => (b ? '有' : '—')
const tiers = pricing.tiers
const rows = [
  ['可看看板', (t) => t.pages.join('、') || '—'],
  ['历史范围', (t) => `近 ${t.history_days} 个交易日`],
  ['下钻明细', (t) => yes(t.detail)],
  ['行业成分股统计', (t) => yes(t.members)],
  ['数据导出（CSV）', (t) => yes(t.export)],
  ...(tiers.some((t) => t.mcp) ? [['MCP 数据服务', (t) => yes(t.mcp)]] : []),
  ['同时在线', (t) => `${t.max_sessions} 处`],
  ...(tiers.some((t) => content.PRICING_EXTRAS[t.role]) ? [['其他', (t) => content.PRICING_EXTRAS[t.role] || '—']] : []),
]
const roles = [...new Set(pricing.plans.map((p) => p.role))]
const plansHtml = roles.length === 0
  ? `<section><h2 style="${H2}">价格还没公布</h2><p>下面是各等级能看什么。</p></section>`
  : roles.map((role) => {
    const ps = pricing.plans.filter((p) => p.role === role)
    return `<section><h2 style="${H2}">${esc(ps[0].role_label)}</h2><ul>${ps.map((p) => `<li>${esc(p.name)}：${yuan(p.price_cents)} ${period(p.duration_days)}${p.per_month_cents !== null ? `，折合每月 ${yuan(p.per_month_cents)}${p.save_cents ? ` · 比月卡省 ${yuan(p.save_cents)}` : ''}` : ''}${p.note ? `。${esc(p.note)}` : ''}</li>`).join('')}</ul></section>`
  }).join('\n      ')
const pricingBody = `<h1 style="${H1}">会员与价格</h1>
      <p>不同等级能看的数据不同。价格以本页为准。</p>
      ${plansHtml}
      <section><h2 style="${H2}">各等级能看什么</h2>
      <table style="border-collapse:collapse;font-size:14px"><thead><tr><th style="text-align:left;padding:4px 8px">权益</th>${tiers.map((t) => `<th style="text-align:left;padding:4px 8px">${esc(t.label)}</th>`).join('')}</tr></thead>
      <tbody>${rows.map(([label, f]) => `<tr><th style="text-align:left;font-weight:400;padding:4px 8px;vertical-align:top">${esc(label)}</th>${tiers.map((t) => `<td style="padding:4px 8px;vertical-align:top">${esc(f(t))}</td>`).join('')}</tr>`).join('')}</tbody></table></section>
      <ul>
        <li>这里只提供市场数据和历史统计，不构成投资建议。</li>
        <li>购买和退款规则见<a href="/terms">《用户协议》</a>。</li>
        <li>订单、退款、发票问题：${serviceName ? `微信服务号「${esc(serviceName)}」或 ` : ''}business@dreamotech.cn。</li>
      </ul>`

const followBody = `<h1 style="${H1}">${esc(content.FOLLOW.title)}</h1>
      <p>${esc(content.FOLLOW.sub)}</p>
      <ul>${content.SOCIAL.map((s) => `<li>${esc(s.platformName)}：${esc(s.name)}<br /><img src="${esc(s.qr)}" alt="${esc(s.qrAlt)}" width="160" height="160" loading="lazy" /></li>`).join('')}</ul>`

const PAGES = [
  { file: 'pricing', body: pricingBody },
  { file: 'follow', body: followBody },
  { file: 'terms', body: legal(terms) },
  { file: 'privacy', body: legal(privacy) },
].map((p) => {
  // 标题和说明都取 seo/site.mjs 的 PUBLIC_PAGES，和 sitemap、llms.txt 同一份
  const meta = PUBLIC_PAGES.find((x) => x.path === `/${p.file}`)
  if (!meta || !meta.desc) throw new Error(`site.mjs 的 PUBLIC_PAGES 缺 /${p.file} 或它的 desc`)
  return { ...p, path: meta.path, title: meta.title, desc: `${FULL_NAME}${meta.title}：${meta.desc}。只提供市场数据与历史统计，不构成投资建议。` }
})

const page = ({ path, title, desc, body, robots }) => {
  const head = [
    `<link rel="canonical" href="${ORIGIN}${path}" />`,
    ...(robots ? [`<meta name="robots" content="${robots}" />`] : []),
  ].map((l) => '    ' + l).join('\n')
  let html = shell
    .replace(/<title>[^<]*<\/title>/, `<title>${esc(title)}</title>`)
    .replace(/<meta name="description" content="[^"]*" \/>/, `<meta name="description" content="${esc(desc)}" />`)
    .replace('  </head>', head + '\n  </head>')
  if (body) html = html.replace('<div id="root"></div>', `<div id="root">\n    <main style="${STYLE}">\n      ${body}\n      ${nav}\n    </main>\n    </div>`)
  return html
}

mkdirSync(dist + 'seo', { recursive: true })
for (const p of PAGES) writeFileSync(`${dist}seo/${p.file}.html`, page({ ...p, title: `${p.title} · ${FULL_NAME}` }))
// 登录页：独立 title、noindex，正文留给 React（表单）
writeFileSync(`${dist}seo/login.html`, page({ path: '/login', title: '登录 / 注册 · 知数星耀', desc: '登录或注册知数星耀量化平台。', robots: 'noindex' }))
console.log(`PRERENDER PAGES OK: ${PAGES.map((p) => p.file).join('、')}、login（noindex）`)
