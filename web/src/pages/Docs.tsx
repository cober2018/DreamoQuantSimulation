// 文档（ZS-162）：/docs 是文档首页，/docs/<篇名> 是正文。文字全部来自 web/content/docs/*.md。
import { useEffect } from 'react'
import { Link, useParams } from 'react-router'
import { ArrowLeft, ArrowRight, ChevronRight } from 'lucide-react'
import { DocsLayout, TitleSearch, type NavGroup } from '@/components/docs/DocsLayout'
import { PAGE_ICONS } from '@/components/shell/pageIcons'
import { Button } from '@/components/ui/button'
import { DOCS, GROUPS, ORDERED, docBySlug, docHref } from '@/docs/content'
import { parseLinks, type Doc } from '@/docs/markdown'
import { PAGES } from '@/lib/pageCatalog'
import { Component as NotFound } from './Stub'

const NAV: NavGroup[] = GROUPS.map((g) => ({ title: g, items: ORDERED.filter((d) => d.meta.group === g).map((d) => ({ to: docHref(d), label: d.meta.title })) }))
const DISCLAIMER = '本平台提供市场数据与历史统计，仅供研究和学习参考，不构成投资建议、证券推荐或交易指令。'

function QuickLinks({ doc, primaryFirst }: { doc: Doc; primaryFirst?: boolean }) {
  const links = parseLinks(doc.meta.links)
  if (!links.length) return null
  return (
    <div className="mt-5 flex flex-wrap gap-2">
      {links.map((l, i) => (
        <Button key={l.to} asChild size="sm" variant={primaryFirst && i === 0 ? 'default' : 'outline'}><Link to={l.to}>{l.label}</Link></Button>
      ))}
    </div>
  )
}

function Home({ doc }: { doc: Doc }) {
  const recent = [...DOCS].filter((d) => d.slug !== 'index' && d.meta.updated).sort((a, b) => b.meta.updated.localeCompare(a.meta.updated) || ORDERED.indexOf(a) - ORDERED.indexOf(b)).slice(0, 5)
  return (
    <DocsLayout groups={NAV} wide>
      <div className="mx-auto max-w-[1100px] py-[var(--s-8)] max-sm:py-[var(--s-6)]">
        <section className="max-w-[640px]">
          <h1 className="text-[clamp(34px,5vw,56px)] font-normal leading-[1.1]" style={{ fontFamily: 'var(--font-display)' }}>{doc.meta.title}</h1>
          <p className="mt-4 text-[length:var(--fs-lg)] leading-[var(--lh-loose)] text-ink-2">{doc.meta.summary}</p>
          <div className="mt-6 max-w-[420px]"><TitleSearch groups={NAV} /></div>
          <QuickLinks doc={doc} primaryFirst />
        </section>

        <section className="mt-[var(--s-9)]" aria-labelledby="pages-h">
          <h2 id="pages-h" className="text-[clamp(22px,2.6vw,30px)] font-normal" style={{ fontFamily: 'var(--font-display)' }}>五个数据页</h2>
          <ul className="mt-5 grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
            {PAGES.map((p) => {
              const Icon = PAGE_ICONS[p.key]
              return (
                <li key={p.key}>
                  <Link to={`/docs/${p.key}`} className="group flex h-full flex-col rounded-[var(--r-3)] border border-[var(--c-line)] bg-[var(--c-surface)] p-4 shadow-[var(--shadow-1)] transition-colors hover:border-[var(--c-line-strong)]">
                    <span className="grid size-9 place-items-center rounded-[var(--r-2)] bg-accent text-primary"><Icon size={17} /></span>
                    <span className="mt-3 font-medium">{p.title}</span>
                    <span className="mt-1.5 text-[length:var(--fs-sm)] leading-relaxed text-ink-3">{p.question}</span>
                    <span className="mt-auto inline-flex items-center gap-1 pt-3 text-[length:var(--fs-sm)] text-primary">怎么看<ArrowRight size={14} className="transition-transform group-hover:translate-x-0.5" /></span>
                  </Link>
                </li>
              )
            })}
          </ul>
        </section>

        <div className="mt-[var(--s-9)] grid gap-10 lg:grid-cols-[1fr_320px]">
          <article className="doc-body" dangerouslySetInnerHTML={{ __html: doc.html }} />
          <section aria-labelledby="recent-h">
            <h2 id="recent-h" className="text-[length:var(--fs-lg)] font-medium">最近更新</h2>
            <ul className="mt-3 divide-y divide-[var(--c-line)] border-y border-[var(--c-line)]">
              {recent.map((d) => (
                <li key={d.slug}><Link to={docHref(d)} className="flex items-baseline justify-between gap-3 py-2.5 text-[length:var(--fs-sm)] hover:text-primary">
                  <span>{d.meta.title}</span><span className="tnum shrink-0 text-ink-3">{d.meta.updated}</span></Link></li>
              ))}
            </ul>
          </section>
        </div>
        <p className="mt-[var(--s-8)] text-[length:var(--fs-xs)] text-ink-3">{DISCLAIMER}</p>
      </div>
    </DocsLayout>
  )
}

function Article({ doc }: { doc: Doc }) {
  const i = ORDERED.indexOf(doc)
  const prev = ORDERED[i - 1]?.slug === 'index' ? undefined : ORDERED[i - 1]
  const next = ORDERED[i + 1]
  return (
    <DocsLayout groups={NAV} headings={doc.headings}>
      <div className="mx-auto max-w-[760px]">
        <nav aria-label="面包屑" className="flex flex-wrap items-center gap-1 text-[length:var(--fs-sm)] text-ink-3">
          <Link to="/docs" className="hover:text-foreground">文档</Link><ChevronRight size={14} aria-hidden />
          <span>{doc.meta.group}</span>
        </nav>
        <h1 className="mt-3 text-[clamp(28px,3.4vw,40px)] font-normal leading-tight" style={{ fontFamily: 'var(--font-display)' }}>{doc.meta.title}</h1>
        {doc.meta.summary && <p className="mt-3 text-[length:var(--fs-lg)] leading-[var(--lh-loose)] text-ink-2">{doc.meta.summary}</p>}
        <QuickLinks doc={doc} />
        <article className="doc-body mt-8" dangerouslySetInnerHTML={{ __html: doc.html }} />
        <p className="mt-10 border-t border-[var(--c-line)] pt-4 text-[length:var(--fs-xs)] text-ink-3">{DISCLAIMER}</p>
        <nav aria-label="上一篇和下一篇" className="mt-6 grid gap-3 sm:grid-cols-2">
          {prev ? <Link to={docHref(prev)} className="rounded-[var(--r-3)] border border-[var(--c-line)] p-4 hover:border-[var(--c-line-strong)]">
            <span className="flex items-center gap-1 text-[length:var(--fs-xs)] text-ink-3"><ArrowLeft size={13} />上一篇</span><span className="mt-1 block">{prev.meta.title}</span></Link> : <span />}
          {next && <Link to={docHref(next)} className="rounded-[var(--r-3)] border border-[var(--c-line)] p-4 text-right hover:border-[var(--c-line-strong)]">
            <span className="flex items-center justify-end gap-1 text-[length:var(--fs-xs)] text-ink-3">下一篇<ArrowRight size={13} /></span><span className="mt-1 block">{next.meta.title}</span></Link>}
        </nav>
      </div>
    </DocsLayout>
  )
}

export function Component() {
  const { slug = 'index' } = useParams()
  const doc = docBySlug(slug)
  useEffect(() => { if (doc) document.title = `${doc.slug === 'index' ? '文档' : doc.meta.title} · 知数星耀文档` }, [doc])
  // 锚点链接（/docs/xxx#小节）进来时滚到对应小节
  useEffect(() => { const id = decodeURIComponent(location.hash.slice(1)); if (id) document.getElementById(id)?.scrollIntoView() }, [doc])
  if (!doc) return <NotFound />
  return doc.meta.layout === 'home' ? <Home doc={doc} /> : <Article doc={doc} />
}
