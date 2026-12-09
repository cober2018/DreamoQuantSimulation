// 文档目录（ZS-162）：web/content/docs/*.md 构建时打包进来（只有文档页这个分块会加载），文件名就是地址 /docs/<文件名>，index 是 /docs。
// 头部字段：title、summary（标题下的引言）、group（左侧分组）、order（组内顺序）、links（快捷按钮）、updated（最近更新）。
import { parseDoc, type Doc } from './markdown'

export const GROUPS = ['产品介绍', '快速开始', '数据页', '指标手册', '账号与会员'] as const

const files = import.meta.glob('/content/docs/*.md', { query: '?raw', import: 'default', eager: true }) as Record<string, string>
export const DOCS: Doc[] = Object.entries(files).map(([path, src]) => parseDoc(path.split('/').pop()!.replace(/\.md$/, ''), src))

export const docHref = (d: Doc) => (d.slug === 'index' ? '/docs' : `/docs/${d.slug}`)
// 左侧目录和「上一篇 / 下一篇」共用的顺序
export const ORDERED: Doc[] = GROUPS.flatMap((g) => DOCS.filter((d) => d.meta.group === g).sort((a, b) => Number(a.meta.order) - Number(b.meta.order)))
export const docBySlug = (slug: string) => DOCS.find((d) => d.slug === slug)
