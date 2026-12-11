// 构建时生成给搜索引擎看的文件（ZS-150），在 vite build 之后、混淆和产物扫描之前运行：
// - dist/spa.html：vite 产出的 index.html 原样复制，给除首页以外的 SPA 路由回退用（和改之前线上的 index.html 一样）；
// - dist/index.html：只给首页 /，head 加 canonical 和 OG，#root 里放静态正文（React 挂载时 createRoot 会整个替换掉）；
// - dist/404.html：nginx 给不存在的路径用，带 noindex；
// - dist/sitemap.xml、dist/llms.txt、dist/robots.txt：内容都来自 seo/site.mjs。
import { copyFileSync, readFileSync, writeFileSync } from 'node:fs'
import { COMPANY_PAGE, DESCRIPTION, ENTRY, FULL_NAME, NAME, ORIGIN, PUBLIC_PAGES, DOCS_INDEXABLE, SECTIONS } from '../seo/site.mjs'

const dist = new URL('../dist/', import.meta.url).pathname
const esc = (s) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;')
const shell = readFileSync(dist + 'index.html', 'utf8')
if (!shell.includes('<div id="root"></div>')) throw new Error('index.html 里找不到空的 <div id="root"></div>')
copyFileSync(dist + 'index.html', dist + 'spa.html')

const head = [
  `<link rel="canonical" href="${ORIGIN}/" />`,
  `<meta property="og:type" content="website" />`,
  `<meta property="og:site_name" content="${FULL_NAME}" />`,
  `<meta property="og:locale" content="zh_CN" />`,
  `<meta property="og:title" content="${FULL_NAME}" />`,
  `<meta property="og:description" content="${esc(DESCRIPTION)}" />`,
  `<meta property="og:url" content="${ORIGIN}/" />`,
  `<meta property="og:image" content="${ORIGIN}/brand/zhishu-logo-horizontal.png" />`,
].map((l) => '    ' + l).join('\n')

const links = PUBLIC_PAGES.filter((p) => p.path !== '/').map((p) => `<a href="${p.path}">${esc(p.title)}</a>`).join(' · ')
const body = `<main style="max-width:42em;margin:0 auto;padding:48px 20px;font:16px/1.75 system-ui,sans-serif;color:#1f2328">
      <h1 style="font-size:40px;font-weight:400;margin:0 0 16px">${NAME}</h1>
${SECTIONS.map((s) => `      <section><h2 style="font-size:18px;margin:24px 0 4px">${esc(s.h)}</h2><p style="margin:0">${esc(s.p)}</p></section>`).join('\n')}
      <p style="margin-top:28px"><a href="${ENTRY.href}">${esc(ENTRY.text)}</a> · <a href="/login">登录</a></p>
      <p><a href="${COMPANY_PAGE}">知数星耀产品介绍（梦氧科技）</a></p>
      <p style="font-size:14px">${links}</p>
    </main>`

let home = shell.replace('  </head>', head + '\n  </head>').replace('<div id="root"></div>', `<div id="root">\n    ${body}\n    </div>`)
writeFileSync(dist + 'index.html', home)

writeFileSync(dist + '404.html', `<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <meta name="robots" content="noindex" />
    <title>没有这个页面 · ${FULL_NAME}</title>
    <link rel="icon" type="image/png" href="/brand/zhishu-favicon.png" />
  </head>
  <body style="max-width:42em;margin:0 auto;padding:64px 20px;font:16px/1.75 system-ui,sans-serif;color:#1f2328">
    <h1 style="font-size:28px;font-weight:400">没有这个页面</h1>
    <p>地址可能输错了，或者页面已经移走。</p>
    <p><a href="/">回到${NAME}首页</a></p>
  </body>
</html>
`)

writeFileSync(dist + 'sitemap.xml', `<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
${[...PUBLIC_PAGES, ...DOCS_INDEXABLE].map((p) => `  <url><loc>${ORIGIN}${p.path}</loc></url>`).join('\n')}
</urlset>
`)

writeFileSync(dist + 'robots.txt', `User-agent: *
Allow: /

Sitemap: ${ORIGIN}/sitemap.xml
`)

writeFileSync(dist + 'llms.txt', `# ${FULL_NAME}

> ${DESCRIPTION}

${SECTIONS.map((s) => `## ${s.h}\n\n${s.p}`).join('\n\n')}

## 入口

- 首页：${ORIGIN}/
- 注册试用：${ORIGIN}${ENTRY.href}
- 产品介绍（梦氧科技）：${COMPANY_PAGE}

## 公开页面

${[...PUBLIC_PAGES, ...DOCS_INDEXABLE].map((p) => `- ${p.title}：${ORIGIN}${p.path}${p.desc ? `（${p.desc}）` : ''}`).join('\n')}

## 免责声明

本平台提供市场数据与历史统计，仅供研究和学习参考，不构成任何投资建议、证券推荐或交易指令。数据可能存在延迟、缺失或误差，请以交易所及上市公司的官方披露为准。
`)
console.log('PRERENDER OK: index.html（首页静态正文）、spa.html、404.html、sitemap.xml、robots.txt、llms.txt')
