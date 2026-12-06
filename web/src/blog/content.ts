// 博客文章（ZS-162）：web/content/blog/*.md，文件名就是地址 /blog/<文件名>（README.md 不算文章）。
// 头部字段缺一项时 scripts/check-blog.mjs 让 build:prod 失败（这里的检查只在浏览器里生效，作为兜底）。没有文章时 /blog 保持 noindex（页面和预渲染都按 POSTS.length 判断）。
import { parseDoc, type Doc } from '@/docs/markdown'

export const REQUIRED = ['title', 'date', 'summary', 'source', 'source_date'] as const
const files = import.meta.glob(['/content/blog/*.md', '!/content/blog/README.md'], { query: '?raw', import: 'default', eager: true }) as Record<string, string>

// 同一天的先后：content/blog/ORDER.txt（一行一个文件名）。写了不存在的文件名时 check-blog.mjs 让构建失败
const orderFile = import.meta.glob('/content/blog/ORDER.txt', { query: '?raw', import: 'default', eager: true }) as Record<string, string>
export const parseOrder = (src = '') => src.split('\n').map((l) => l.trim()).filter((l) => l && !l.startsWith('#'))

export function loadPosts(entries: [string, string][], order: string[] = []): Doc[] {
  const posts = entries.map(([path, src]) => {
    const slug = path.split('/').pop()!.replace(/\.md$/, '')
    if (!/^[a-z0-9-]+$/.test(slug)) throw new Error(`博客文件名只能用小写字母、数字和连字符：${slug}`)
    const d = parseDoc(slug, src)
    const miss = REQUIRED.filter((k) => !d.meta[k])
    if (miss.length) throw new Error(`博客 ${slug}.md 缺少：${miss.join('、')}`)
    if (!/^\d{4}-\d{2}-\d{2}$/.test(d.meta.date) || !/^\d{4}-\d{2}-\d{2}$/.test(d.meta.source_date)) throw new Error(`博客 ${slug}.md 的日期要写成 YYYY-MM-DD`)
    return d
  })
  const unknown = order.filter((s) => !posts.some((p) => p.slug === s))
  if (unknown.length) throw new Error(`ORDER.txt 里有不存在的文章：${unknown.join('、')}`)
  const rank = (s: string) => (order.includes(s) ? order.indexOf(s) : order.length)
  return posts.sort((a, b) => b.meta.date.localeCompare(a.meta.date) || rank(a.slug) - rank(b.slug) || a.slug.localeCompare(b.slug))
}

export const POSTS: Doc[] = loadPosts(Object.entries(files), parseOrder(Object.values(orderFile)[0]))
export const postBySlug = (slug: string) => POSTS.find((p) => p.slug === slug)
// 「内容仅作科普，不构成投资建议。」是用户 12-05 规定的必带原句，一字不改；后面重复的「不构成投资建议」合并掉
export const BLOG_DISCLAIMER = '内容仅作科普，不构成投资建议。本文只讨论市场数据和统计方法，不构成证券推荐或交易指令。文中数据为历史统计，不代表未来表现。'
