// 构建前检查博客（ZS-162）：web/src/blog/content.ts 的同一套规则，在 build:prod 里先跑，
// 不合格就让构建失败，不让问题带到线上（页面里的同样检查只在浏览器打开时才会报错）。
// 规则：文件名只用小写字母、数字、连字符；头部 title、date、summary、source、source_date 都要有；
// 两个日期写成 YYYY-MM-DD；ORDER.txt 里的文件名都要存在。
import { readdirSync, readFileSync, existsSync } from 'node:fs'

const dir = new URL('../content/blog/', import.meta.url)
const REQUIRED = ['title', 'date', 'summary', 'source', 'source_date']
const errs = []
const slugs = readdirSync(dir).filter((f) => f.endsWith('.md') && f !== 'README.md').map((f) => f.slice(0, -3))
for (const slug of slugs) {
  if (!/^[a-z0-9-]+$/.test(slug)) errs.push(`文件名只能用小写字母、数字和连字符：${slug}`)
  const m = readFileSync(new URL(`${slug}.md`, dir), 'utf8').match(/^---\n([\s\S]*?)\n---\n?/)
  const meta = {}
  for (const line of (m ? m[1] : '').split('\n')) {
    const i = line.indexOf(':')
    if (i > 0) meta[line.slice(0, i).trim()] = line.slice(i + 1).trim()
  }
  const miss = REQUIRED.filter((k) => !meta[k])
  if (miss.length) errs.push(`${slug}.md 缺少：${miss.join('、')}`)
  for (const k of ['date', 'source_date']) if (meta[k] && !/^\d{4}-\d{2}-\d{2}$/.test(meta[k])) errs.push(`${slug}.md 的 ${k} 要写成 YYYY-MM-DD`)
}
const orderPath = new URL('ORDER.txt', dir)
const order = existsSync(orderPath) ? readFileSync(orderPath, 'utf8').split('\n').map((l) => l.trim()).filter((l) => l && !l.startsWith('#')) : []
const unknown = order.filter((s) => !slugs.includes(s))
if (unknown.length) errs.push(`ORDER.txt 里有不存在的文章：${unknown.join('、')}`)
if (errs.length) { console.error('BLOG CHECK FAILED:\n- ' + errs.join('\n- ')); process.exit(1) }
console.log(`BLOG OK: ${slugs.length} 篇，ORDER.txt 列了 ${order.length} 篇`)
