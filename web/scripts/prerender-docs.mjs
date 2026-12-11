// 公开文档的静态正文（12-11，总控：让不执行 JS 的读取方也能读到文档）。在 prerender-pages.mjs 之后运行。
// 生成 dist/seo/docs.html（文档首页，含全部篇目链接）和 dist/seo/docs-<篇名>.html（每篇完整正文）。
// 正文用 src/docs/content.ts 里已经渲染好的 html（和 /docs 页面同一份），独立 title、canonical，不加 noindex。
// nginx 对 /docs 和 /docs/<篇名> 先找这里的文件；不存在的篇名直接 404。
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { createServer } from 'vite'
import { FULL_NAME, ORIGIN, DOCS_PAGES } from '../seo/site.mjs'

const root = new URL('..', import.meta.url).pathname
const dist = root + 'dist/'
const shell = readFileSync(dist + 'spa.html', 'utf8')
if (!shell.includes('<div id="root"></div>')) throw new Error('spa.html 里找不到空的 <div id="root"></div>')
const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;')

const vite = await createServer({ root, logLevel: 'error', server: { middlewareMode: true, hmr: false }, appType: 'custom', optimizeDeps: { noDiscovery: true } })
let content
try {
  content = await vite.ssrLoadModule('/src/docs/content.ts')
} finally {
  await vite.close()
}
const { DOCS, GROUPS, ORDERED, docHref } = content

const STYLE = 'max-width:46em;margin:0 auto;padding:40px 20px;font:16px/1.75 system-ui,sans-serif;color:#1f2328'
const H1 = 'font-size:32px;font-weight:400;margin:0 0 12px'
const nav = `<p style="font-size:14px"><a href="/">知数星耀首页</a> · <a href="/docs">文档</a> · <a href="/pricing">会员与价格</a> · <a href="/terms">用户协议</a> · <a href="/privacy">隐私政策</a></p>`
const DISCLAIMER = '本平台提供市场数据与历史统计，仅供研究和学习参考，不构成投资建议、证券推荐或交易指令。'

// 篇目列表（首页用）：按分组，组内按 order
const list = GROUPS.map((g) => {
  const items = ORDERED.filter((d) => d.meta.group === g)
  return items.length ? `<h2 style="font-size:17px;margin:22px 0 6px">${esc(g)}</h2><ul>${items.map((d) => `<li><a href="${docHref(d)}">${esc(d.meta.title)}</a>：${esc(d.meta.summary)}</li>`).join('')}</ul>` : ''
}).join('')

const docPage = (d) => {
  const isIndex = d.slug === 'index'
  const body = `<h1 style="${H1}">${esc(d.meta.title)}</h1>
      <p>${esc(d.meta.summary)}</p>
      <article>${d.html}</article>
      ${isIndex ? list : ''}
      <p style="font-size:14px;color:#59636e">${esc(DISCLAIMER)}</p>`
  const path = isIndex ? '/docs' : `/docs/${d.slug}`
  const title = isIndex ? `${d.meta.title} · ${FULL_NAME}` : `${d.meta.title} · 文档 · ${FULL_NAME}`
  const desc = `${FULL_NAME}文档：${d.meta.summary}`
  return { path, file: isIndex ? 'docs' : `docs-${d.slug}`, html: shell
    .replace(/<title>[^<]*<\/title>/, `<title>${esc(title)}</title>`)
    .replace(/<meta name="description" content="[^"]*" \/>/, `<meta name="description" content="${esc(desc)}" />`)
    .replace('  </head>', `    <link rel="canonical" href="${ORIGIN}${path}" />${DOCS_PAGES.find((x) => x.path === path)?.indexable === false ? '\n    <meta name="robots" content="noindex" />' : ''}\n  </head>`)
    .replace('<div id="root"></div>', `<div id="root">\n    <main style="${STYLE}">\n      ${body}\n      ${nav}\n    </main>\n    </div>`) }
}

mkdirSync(dist + 'seo', { recursive: true })
const pages = DOCS.map(docPage)
for (const p of pages) writeFileSync(`${dist}seo/${p.file}.html`, p.html)
// 篇名必须和 site.mjs 的 DOCS_PAGES 一一对应，缺一篇构建失败，免得 sitemap 列了打不开的地址
const want = new Set(DOCS_PAGES.map((x) => x.path))
const have = new Set(pages.map((p) => p.path))
for (const w of want) if (!have.has(w)) throw new Error(`site.mjs 的 DOCS_PAGES 里有 ${w}，但 content/docs 没有这一篇`)
for (const h of have) if (!want.has(h)) throw new Error(`content/docs 里有 ${h}，但 site.mjs 的 DOCS_PAGES 没列（要进 sitemap 就补上）`)
console.log(`PRERENDER DOCS OK: ${pages.length} 页（/docs 首页 + ${pages.length - 1} 篇）`)
