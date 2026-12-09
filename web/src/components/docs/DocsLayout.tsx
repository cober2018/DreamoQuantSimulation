// 文档站版式（ZS-162 第二轮，参考 Claude 文档站的布局，品牌和配色用知数星耀自己的）：
// 页头 → 左侧分组目录（带标题搜索）· 中间正文 · 右侧「本页内容」。窄屏左侧目录收进抽屉，右侧小目录隐藏。博客页之后也用这一套。
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Link, useLocation } from 'react-router'
import { Menu, Search, X } from 'lucide-react'
import { SiteHeader } from '@/components/site/SiteHeader'
import { SiteFooter } from '@/components/site/SiteFooter'
import { SKIP_LINK } from '@/components/site/wrap'
import { cn } from '@/lib/utils'
import type { Heading } from '@/docs/markdown'

export interface NavGroup { title: string; items: { to: string; label: string }[] }

export function TitleSearch({ groups, onPick, autoFocus, placeholder = '搜索文档标题' }: { groups: NavGroup[]; onPick?: () => void; autoFocus?: boolean; placeholder?: string }) {
  const [q, setQ] = useState('')
  const hits = q.trim() ? groups.flatMap((g) => g.items.map((it) => ({ ...it, group: g.title }))).filter((it) => it.label.toLowerCase().includes(q.trim().toLowerCase())) : []
  return (
    <div className="relative">
      <label className="flex h-9 items-center gap-2 rounded-[var(--r-2)] border border-[var(--c-line)] bg-[var(--c-surface)] px-3 text-[length:var(--fs-sm)] text-ink-3 focus-within:border-[var(--c-line-strong)]">
        <Search size={15} aria-hidden />
        <input value={q} onChange={(e) => setQ(e.target.value)} autoFocus={autoFocus} placeholder={placeholder} aria-label={placeholder}
          className="min-w-0 flex-1 bg-transparent text-foreground outline-none placeholder:text-ink-3" />
      </label>
      {q.trim() && (
        <ul role="listbox" aria-label="搜索结果" className="absolute inset-x-0 top-10 z-20 max-h-72 overflow-auto rounded-[var(--r-2)] border border-[var(--c-line-strong)] bg-[var(--c-surface)] p-1 shadow-[var(--shadow-2)]">
          {hits.length ? hits.map((h) => (
            <li key={h.to}><Link to={h.to} onClick={() => { setQ(''); onPick?.() }} className="flex items-baseline justify-between gap-3 rounded-[var(--r-1)] px-2.5 py-2 text-[length:var(--fs-sm)] hover:bg-surface-hover">
              <span>{h.label}</span><span className="shrink-0 text-[length:var(--fs-xs)] text-ink-3">{h.group}</span></Link></li>
          )) : <li className="px-2.5 py-2 text-[length:var(--fs-sm)] text-ink-3">没有找到标题包含「{q.trim()}」的内容</li>}
        </ul>
      )}
    </div>
  )
}

function SideNav({ groups, onPick, label }: { groups: NavGroup[]; onPick?: () => void; label: string }) {
  const { pathname } = useLocation()
  return (
    <nav aria-label={label} className="space-y-6">
      {groups.map((g) => (
        <div key={g.title}>
          <p className="mb-1.5 px-2.5 text-[length:var(--fs-sm)] font-medium text-foreground">{g.title}</p>
          <ul className="space-y-0.5">
            {g.items.map((it) => {
              const cur = pathname.replace(/\/+$/, '') === it.to
              return (
                <li key={it.to}><Link to={it.to} onClick={onPick} aria-current={cur ? 'page' : undefined}
                  className={cn('block rounded-[var(--r-2)] px-2.5 py-1.5 text-[length:var(--fs-sm)] text-ink-2 transition-colors hover:bg-surface-hover hover:text-foreground',
                    cur && 'bg-[var(--c-accent-soft,var(--c-surface-hover))] text-foreground')}>{it.label}</Link></li>
              )
            })}
          </ul>
        </div>
      ))}
    </nav>
  )
}

// 右侧「本页内容」：滚动时高亮当前所在的小节
function Toc({ headings }: { headings: Heading[] }) {
  const [active, setActive] = useState('')
  useEffect(() => {
    const els = headings.map((h) => document.getElementById(h.id)).filter(Boolean) as HTMLElement[]
    if (!els.length) return
    const io = new IntersectionObserver((es) => {
      const vis = es.filter((e) => e.isIntersecting).sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top)
      if (vis[0]) setActive(vis[0].target.id)
    }, { rootMargin: '0px 0px -70% 0px' })
    els.forEach((el) => io.observe(el))
    return () => io.disconnect()
  }, [headings])
  if (!headings.length) return null
  return (
    <nav aria-label="本页内容" className="sticky top-6">
      <p className="mb-2 text-[length:var(--fs-xs)] font-medium text-ink-3">本页内容</p>
      <ul className="border-l border-[var(--c-line)]">
        {headings.map((h) => (
          <li key={h.id}><a href={`#${h.id}`} className={cn('-ml-px block border-l py-1 text-[length:var(--fs-sm)] leading-snug text-ink-3 transition-colors hover:text-foreground',
            h.level === 3 ? 'pl-6' : 'pl-3', active === h.id ? 'border-[var(--c-accent)] text-foreground' : 'border-transparent')}>{h.text}</a></li>
        ))}
      </ul>
    </nav>
  )
}

// navLabel：抽屉按钮和目录的名字（文档「文档目录」，博客「文章列表」）
export function DocsLayout({ groups, headings = [], children, wide, navLabel = '文档目录', searchLabel }: { groups: NavGroup[]; headings?: Heading[]; children: ReactNode; wide?: boolean; navLabel?: string; searchLabel?: string }) {
  const [open, setOpen] = useState(false)
  const btn = useRef<HTMLButtonElement>(null)
  const { pathname } = useLocation()
  useEffect(() => { setOpen(false) }, [pathname])
  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') { setOpen(false); btn.current?.focus() } }
    document.addEventListener('keydown', onKey)
    document.body.style.overflow = 'hidden'
    return () => { document.removeEventListener('keydown', onKey); document.body.style.overflow = '' }
  }, [open])

  return (
    <div className="flex min-h-screen flex-col bg-[var(--c-bg)] text-foreground">
      <a className={SKIP_LINK} href="#main">跳到正文</a>
      <SiteHeader />
      {!wide && (
        <div className="sticky top-0 z-10 flex h-11 items-center border-b border-[var(--c-line)] bg-[var(--c-bg)] px-4 min-[900px]:hidden">
          <button ref={btn} type="button" onClick={() => setOpen(true)} aria-expanded={open} aria-controls="docs-drawer"
            className="inline-flex items-center gap-2 text-[length:var(--fs-sm)] text-ink-2"><Menu size={16} aria-hidden />{navLabel}</button>
        </div>
      )}
      <div className={cn('mx-auto flex w-full max-w-[1440px] flex-1', wide ? 'px-6 max-sm:px-4' : 'px-0')}>
        {!wide && (
          <aside className="w-[264px] shrink-0 border-r border-[var(--c-line)] max-[899px]:hidden">
            <div className="sticky top-0 max-h-screen overflow-y-auto px-3 py-6">
              <div className="mb-5"><TitleSearch groups={groups} placeholder={searchLabel} /></div>
              <SideNav groups={groups} label={navLabel} />
            </div>
          </aside>
        )}
        <main id="main" className={cn('min-w-0 flex-1', !wide && 'px-10 py-8 max-[1199px]:px-8 max-sm:px-4 max-sm:py-6')}>{children}</main>
        {!wide && (
          <aside className="w-[220px] shrink-0 py-8 pr-6 max-[1199px]:hidden"><Toc headings={headings} /></aside>
        )}
      </div>
      <SiteFooter />
      {open && (
        <div className="fixed inset-0 z-[var(--z-header)] min-[900px]:hidden">
          <button type="button" aria-label="关闭目录" onClick={() => setOpen(false)} className="absolute inset-0 bg-black/40" />
          <div id="docs-drawer" role="dialog" aria-modal="true" aria-label={navLabel}
            className="absolute inset-y-0 left-0 flex w-[min(320px,86vw)] flex-col bg-[var(--c-bg)] shadow-[var(--shadow-2)]">
            <div className="flex h-12 items-center justify-between border-b border-[var(--c-line)] px-4">
              <span className="text-[length:var(--fs-sm)] font-medium">{navLabel}</span>
              <button type="button" aria-label="关闭目录" onClick={() => { setOpen(false); btn.current?.focus() }} className="grid size-8 place-items-center rounded-[var(--r-2)] hover:bg-surface-hover"><X size={16} /></button>
            </div>
            <div className="flex-1 overflow-y-auto px-3 py-4">
              <div className="mb-5"><TitleSearch groups={groups} placeholder={searchLabel} onPick={() => setOpen(false)} /></div>
              <SideNav groups={groups} label={navLabel} onPick={() => setOpen(false)} />
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
