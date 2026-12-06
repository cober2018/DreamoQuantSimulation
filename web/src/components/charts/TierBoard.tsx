import { useRef, useState } from 'react'
import { motion } from 'motion/react'
import { cn } from '@/lib/utils'
import { APPEAR_WINDOW, appear, collapseKeeping } from '@/lib/expand'
import { useReducedMotionLive } from '@/lib/motion'

// 梯队看板（涨停、跌停共用）：最高档在上、首档在下；每档一行 = 档名、家数、短条、个股名称标签。
// 名单取自接口 stocks[]（代码、名称、当日涨跌幅、连板数、首次封板、最近封板），顺序用接口给的，前端不重排；接口没给名单时只显示家数和短条。
// 档名以接口为准，前端不推算。封板时间没给时留空，不写 0、也不写「数据待更新」。最近封板和首次相同的只显示一次。
export interface TierStock {
  stock_code?: string
  stock_name?: string
  change_pct?: number | null
  limit_times?: number | null
  first_seal_time?: string | null
  last_seal_time?: string | null
}
export interface Tier { tier: string; count: number | null; stocks?: TierStock[] | null }

const FOLD = 12

const pctText = (v: number | null | undefined) => (v == null ? null : `${v > 0 ? '+' : ''}${v.toFixed(2)}%`)
const clock = (v: string | null | undefined) => (v ? v.slice(0, 5) : null)
const stockTip = (s: TierStock) => [s.stock_name, s.stock_code, pctText(s.change_pct),
  s.first_seal_time ? `首封 ${s.first_seal_time}` : '首封 —',
  s.last_seal_time ? `最近封板 ${s.last_seal_time}` : '最近封板 —'].filter(Boolean).join(' · ')

export function TierBoard({ tiers, kind, keyword, label, onExpand }: { tiers: Tier[]; kind: 'up' | 'down'; keyword: string; label: string; onExpand?: () => void }) {
  const [open, setOpen] = useState<Record<string, boolean>>({})
  // ZW-7：rev 只在「展开」时加一，作为 layoutDependency：只有展开那一下才测量、做 FLIP，数据刷新、悬停都不测
  const [rev, setRev] = useState(0)
  const [fading, setFading] = useState<string | null>(null)
  const expandAt = useRef(0)
  const toggle = (tier: string, expanded: boolean, btn: HTMLElement) => {
    if (fading === tier) return          // 正在淡出收起，再点也是收起，不重复排一次
    if (!expanded) { expandAt.current = performance.now(); setRev((n) => n + 1); onExpand?.(); setOpen((o) => ({ ...o, [tier]: true })); return }
    collapseKeeping(btn, (v) => setFading(v ? tier : null), () => setOpen((o) => ({ ...o, [tier]: false })))
  }
  const recent = performance.now() - expandAt.current < APPEAR_WINDOW
  const reduce = useReducedMotionLive()
  const layoutT = { duration: reduce ? 0 : 0.28, ease: 'easeInOut' as const }
  const rows = [...tiers].reverse() // 接口按首档到最高档给出，这里最高档在上
  const max = Math.max(...rows.map((r) => r.count ?? 0), 1)
  const kw = keyword.trim()
  const color = kind === 'up' ? 'var(--c-up)' : 'var(--c-down)'
  return (
    <ul className="space-y-3" role="group" aria-label={label}>
      {rows.map((r, i) => {
        const fromBottom = rows.length - 1 - i
        const alpha = rows.length > 1 ? 0.45 + 0.55 * (1 - fromBottom / (rows.length - 1)) : 1
        const stocks = r.stocks ?? []
        const expanded = !!open[r.tier]
        const shown = expanded ? stocks : stocks.slice(0, FOLD)
        const truncated = r.count != null && stocks.length > 0 && r.count > stocks.length
        return (
          <motion.li layout="position" layoutDependency={rev} transition={layoutT} key={r.tier} className="flex flex-col gap-1.5 sm:flex-row sm:items-start sm:gap-3">
            <div className="flex shrink-0 items-center gap-3 sm:w-[288px]">
              <span className="w-[88px] shrink-0 text-xs text-ink-2">{r.tier}</span>
              <span className="num-display w-10 shrink-0 text-right text-base">{r.count ?? '—'}</span>
              <span className="relative h-4 w-[120px] max-w-full min-w-0 flex-1 sm:flex-none">
                <motion.i className="absolute inset-y-0 left-0 rounded-[2px]" style={{ background: color, opacity: alpha }}
                  initial={{ width: 0 }} animate={{ width: `${((r.count ?? 0) / max) * 100}%` }} transition={{ duration: 0.6, delay: 0.1 + fromBottom * 0.09, ease: [0.22, 1, 0.36, 1] }} />
              </span>
            </div>
            {stocks.length > 0 && (
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap gap-1.5">
                  {shown.map((s, k) => {
                    const hit = !!kw && !!s.stock_name?.includes(kw)
                    const extra = k >= FOLD
                    const enter = extra && recent ? appear(k - FOLD) : null
                    return (
                      <span key={`${s.stock_code ?? s.stock_name}-${k}`} title={stockTip(s)} style={enter?.style}
                        className={cn('inline-flex items-baseline gap-1.5 rounded border px-1.5 py-1 text-xs leading-none transition-opacity', hit ? 'border-primary bg-accent font-medium' : 'bg-background/60', kw && !hit && 'opacity-45', enter?.className, extra && fading === r.tier && 'expand-out')}>
                        <span>{s.stock_name || s.stock_code || '—'}</span>
                        {s.stock_name && s.stock_code && <span className="tnum text-[10px] text-ink-3">{s.stock_code}</span>}
                        {s.change_pct != null && <span className={cn('tnum', s.change_pct > 0 ? 'text-up' : s.change_pct < 0 ? 'text-down' : '')}>{pctText(s.change_pct)}</span>}
                        {clock(s.first_seal_time) && <span className="tnum text-[10px] text-ink-3">{clock(s.first_seal_time)}</span>}
                        {clock(s.last_seal_time) && s.last_seal_time !== s.first_seal_time && <span className="tnum text-[10px] text-ink-3">{clock(s.last_seal_time)}</span>}
                      </span>
                    )
                  })}
                  {stocks.length > FOLD && (
                    <motion.button layout="position" layoutDependency={rev} transition={layoutT} type="button" aria-expanded={expanded}
                      onClick={(e) => toggle(r.tier, expanded, e.currentTarget)} className="cursor-pointer rounded px-1.5 py-0.5 text-xs text-primary hover:underline">
                      {expanded ? '收起' : `展开全部 ${stocks.length} 只`}
                    </motion.button>
                  )}
                </div>
                {truncated && <p className="mt-1 text-[11px] text-ink-3">共 {r.count} 只，名单仅列出前 {stocks.length} 只。</p>}
              </div>
            )}
          </motion.li>
        )
      })}
      <motion.li layout="position" layoutDependency={rev} transition={layoutT} className="text-right text-[11px] text-ink-3">单位：只</motion.li>
    </ul>
  )
}
