// 博客（ZS-162）：/blog 文章列表，/blog/<文件名> 文章页。版式和文档共用 DocsLayout。
// 文章页：标题、日期、「首发于公众号 知数Talk · 原文日期」、正文、免责。没有文章时列表页显示「文章整理中」并加 noindex。
import { useEffect } from 'react'
import { Link, useParams } from 'react-router'
import { ArrowLeft, ArrowRight, ChevronRight } from 'lucide-react'
import { DocsLayout, type NavGroup } from '@/components/docs/DocsLayout'
import { EmptyState } from '@/components/site/EmptyState'
import { Button } from '@/components/ui/button'
import { BLOG_DISCLAIMER, POSTS, postBySlug } from '@/blog/content'
import type { Doc } from '@/docs/markdown'
import { Component as NotFound } from './Stub'

const NAV: NavGroup[] = [{ title: '最近文章', items: POSTS.slice(0, 20).map((p) => ({ to: `/blog/${p.slug}`, label: p.meta.title })) }]
// 来源一行按 source 原样显示：公众号改写的「首发于公众号 知数Talk · 原文 日期」，原创的「知数星耀原创 · 日期」
const Source = ({ p }: { p: Doc }) => <>{p.meta.source} · {p.meta.source.includes('公众号') ? '原文 ' : ''}{p.meta.source_date}</>

function useRobots(noindex: boolean) {
  useEffect(() => {
    if (!noindex) return
    const m = document.createElement('meta'); m.name = 'robots'; m.content = 'noindex'
    document.head.appendChild(m)
    return () => m.remove()
  }, [noindex])
}

function List() {
  useRobots(POSTS.length === 0)
  return (
    <DocsLayout groups={NAV} wide navLabel="文章列表" searchLabel="搜索文章标题">
      <div className="mx-auto max-w-[860px] py-[var(--s-8)] max-sm:py-[var(--s-6)]">
        <h1 className="text-[clamp(32px,4.4vw,48px)] font-normal leading-[1.15]" style={{ fontFamily: 'var(--font-display)' }}>博客</h1>
        <p className="mt-3 text-[length:var(--fs-lg)] leading-[var(--lh-loose)] text-ink-2">聊市场数据的读法、统计方法和数据工程。文章大多首发于公众号「知数Talk」。</p>
        {POSTS.length === 0 ? (
          <EmptyState title="文章整理中" desc="第一批文章正在整理，上线后会在这里列出。">
            <Button asChild variant="outline" size="sm"><Link to="/docs">先看文档</Link></Button>
          </EmptyState>
        ) : (
          <ul className="mt-8 divide-y divide-[var(--c-line)] border-y border-[var(--c-line)]">
            {POSTS.map((p) => (
              <li key={p.slug}>
                <Link to={`/blog/${p.slug}`} className="group block py-6">
                  <p className="tnum text-[length:var(--fs-sm)] text-ink-3">{p.meta.date}</p>
                  <h2 className="mt-1 text-[length:var(--fs-lg)] font-semibold leading-snug group-hover:text-primary">{p.meta.title}</h2>
                  <p className="mt-2 text-[length:var(--fs-md)] leading-[var(--lh-loose)] text-ink-2">{p.meta.summary}</p>
                  <p className="mt-2 text-[length:var(--fs-xs)] text-ink-3"><Source p={p} /></p>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </div>
    </DocsLayout>
  )
}

function Post({ p }: { p: Doc }) {
  // 上一篇 / 下一篇按列表页顺序（新的在前）
  const i = POSTS.indexOf(p), prev = POSTS[i - 1], next = POSTS[i + 1]
  return (
    <DocsLayout groups={NAV} headings={p.headings} navLabel="文章列表" searchLabel="搜索文章标题">
      <div className="mx-auto max-w-[760px]">
        <nav aria-label="面包屑" className="flex items-center gap-1 text-[length:var(--fs-sm)] text-ink-3">
          <Link to="/blog" className="hover:text-foreground">博客</Link><ChevronRight size={14} aria-hidden /><span className="tnum">{p.meta.date}</span>
        </nav>
        <h1 className="mt-3 text-[clamp(28px,3.4vw,40px)] font-normal leading-tight" style={{ fontFamily: 'var(--font-display)' }}>{p.meta.title}</h1>
        <p className="mt-3 text-[length:var(--fs-sm)] text-ink-3"><time dateTime={p.meta.date} className="tnum">{p.meta.date}</time><span className="mx-2">·</span><Source p={p} /></p>
        <p className="mt-4 text-[length:var(--fs-lg)] leading-[var(--lh-loose)] text-ink-2">{p.meta.summary}</p>
        <article className="doc-body mt-8" dangerouslySetInnerHTML={{ __html: p.html }} />
        <p className="mt-10 border-t border-[var(--c-line)] pt-4 text-[length:var(--fs-xs)] leading-relaxed text-ink-3">{BLOG_DISCLAIMER}</p>
        <nav aria-label="上一篇和下一篇" className="mt-6 grid gap-3 sm:grid-cols-2">
          {prev ? <Link to={`/blog/${prev.slug}`} className="rounded-[var(--r-3)] border border-[var(--c-line)] p-4 hover:border-[var(--c-line-strong)]">
            <span className="flex items-center gap-1 text-[length:var(--fs-xs)] text-ink-3"><ArrowLeft size={13} />上一篇</span><span className="mt-1 block">{prev.meta.title}</span></Link> : <span />}
          {next && <Link to={`/blog/${next.slug}`} className="rounded-[var(--r-3)] border border-[var(--c-line)] p-4 text-right hover:border-[var(--c-line-strong)]">
            <span className="flex items-center justify-end gap-1 text-[length:var(--fs-xs)] text-ink-3">下一篇<ArrowRight size={13} /></span><span className="mt-1 block">{next.meta.title}</span></Link>}
        </nav>
        <Link to="/blog" className="mt-6 inline-flex items-center gap-1 text-[length:var(--fs-sm)] text-primary"><ArrowLeft size={14} />全部文章</Link>
      </div>
    </DocsLayout>
  )
}

export function Component() {
  const { slug } = useParams()
  const p = slug ? postBySlug(slug) : undefined
  useEffect(() => { document.title = p ? `${p.meta.title} · 知数星耀博客` : '博客 · 知数星耀' }, [p])
  if (slug && !p) return <NotFound />
  return p ? <Post p={p} /> : <List />
}
