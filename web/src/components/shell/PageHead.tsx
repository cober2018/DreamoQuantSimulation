import type { ReactNode } from 'react'

// 账号、套餐、后台这类非数据页的页头：标题 + 一行说明（数据页用 PageFrame）
export function PageHead({ title, sub, badge }: { title: string; sub?: ReactNode; badge?: ReactNode }) {
  return (
    <header className="mb-6">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <h1 data-page-title tabIndex={-1} className="rounded-sm text-[30px] font-normal leading-tight outline-none focus-visible:ring-2 focus-visible:ring-ring/50" style={{ fontFamily: 'var(--font-display)' }}>{title}</h1>
        {badge}
      </div>
      {sub && <p className="mt-1.5 text-sm text-ink-3">{sub}</p>}
    </header>
  )
}
