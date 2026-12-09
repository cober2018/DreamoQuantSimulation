// 近 N 日回看：日期拖动条 + 四个联动格子（成交额、上涨占比、涨停、封板率）+ 对比图。
// 首页演示（intro/data/sample.json 的静态样例，带入场演示）和登录后的市场总览（实时数据）共用（12-03 用户要求总览也放这一块）。
// 移动日期，四个数字、曲线上的标记、对比图上的竖线一起切到那一天。缺数留空，不补 0：数字「—」、写「当日数据暂缺」，图下注明缺哪几天。
import { Fragment, useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { HaloSegmented } from '@/components/fx/halo-segmented'
import Scrubber from '@/components/fx/scrubber'
import { SeriesChart } from '@/components/charts/SeriesChart'
import { TrendTile } from '@/components/charts/TrendTile'
import { cn } from '@/lib/utils'
import { DAY_GAP, NO_DATA, gapNote } from '@/lib/gaps'
import type { TileKey } from '@/intro/content'

export interface ReviewDay { d: string; turnover: number | null; up_share?: number | null; up: number | null; down: number | null; limit_up: number | null; limit_down: number | null; broken: number | null; ratio: number | null; seal: number | null; missing?: boolean }

const int = (v: number) => v.toLocaleString('zh-CN', { maximumFractionDigits: 0 })
const weekday = (d: string) => new Date(`${d}T00:00:00`).toLocaleDateString('zh-CN', { weekday: 'long' })
// 入场演示：从第一天走到最后一天。数字滚动明显卡顿时，把 FROM 改成 N - 20 只走最后 20 天
const SWEEP = { from: 0, ms: 1800, tick: 60 }
const PCT = { style: 'percent', minimumFractionDigits: 1, maximumFractionDigits: 1 } as const

const signed = (v: number) => `${v > 0 ? '+' : ''}${int(v)}`
const diffText = (cur: number | null, prev: number | null | undefined) => (cur == null ? DAY_GAP : prev != null ? `较前一日 ${signed(cur - prev)}` : '')
const join = (...parts: string[]) => parts.filter(Boolean).join(' · ')

function useNarrow(px: number) {
  const [n, setN] = useState(() => window.innerWidth < px)
  useEffect(() => {
    const mq = window.matchMedia(`(max-width: ${px - 1}px)`)
    const on = () => setN(mq.matches)
    on()
    mq.addEventListener('change', on)
    return () => mq.removeEventListener('change', on)
  }, [px])
  return n
}

type Compare = 'limit' | 'flow'
const COMPARE = [{ value: 'limit', label: <span className="whitespace-nowrap">涨停 · 跌停 · 炸板</span> }, { value: 'flow', label: <span className="whitespace-nowrap">成交额 · 上涨占比</span> }]
// 有「上涨个股成交额占比」时，成交额柱拆成「上涨股成交」（红）+「其余」叠在一起（12-03 用户要求）
const FLOW_SPLIT_LEGEND = [{ label: '上涨股成交（亿元）', color: 'var(--c-up)' }, { label: '其余成交（亿元）', color: 'var(--c-viz-1)' }, { label: '上涨占比', color: 'var(--c-series-2)' }]
const NO_SPLIT = 'color-mix(in oklab, var(--c-viz-1) 28%, transparent)'
const pct1 = (v: number) => `${(v * 100).toFixed(1)}%`
const LEGEND: Record<Compare, { label: string; color: string }[]> = {
  limit: [{ label: '涨停', color: 'var(--c-up)' }, { label: '跌停', color: 'var(--c-down)' }, { label: '炸板', color: 'var(--c-series-4)' }],
  flow: [{ label: '成交额（亿元）', color: 'var(--c-viz-1)' }, { label: '上涨占比', color: 'var(--c-series-2)' }],
}

export function ReviewBoard({ days, flash = null, sweep = false, footer, className }: { days: ReviewDay[]; flash?: { key: TileKey; n: number } | null; sweep?: boolean; footer?: ReactNode; className?: string }) {
  const N = days.length
  const DAYS = days
  const RANGE = { start: days[0]?.d ?? '', end: days[N - 1]?.d ?? '', n: N }
  const [sel, setSel] = useState(N - 1)
  // 数据换了（换日期、刷新）就回到最新一日
  useEffect(() => { setSel(N - 1) }, [days, N])
  const [cmp, setCmp] = useState<Compare>('limit')
  const [flashKey, setFlashKey] = useState<TileKey | null>(null)
  const cardRef = useRef<HTMLDivElement>(null)
  const sweeping = useRef(false)
  const played = useRef(false)
  const narrow = useNarrow(640)

  // 访客一碰（指针按下、键盘、移到曲线上）就停掉入场演示
  const stop = useCallback(() => { sweeping.current = false }, [])
  const pick = useCallback((i: number | null) => { if (i == null) return; stop(); setSel(i) }, [stop])

  useEffect(() => {
    const el = cardRef.current
    if (!sweep || !el || played.current || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
    let timer = 0
    const io = new IntersectionObserver(([e]) => {
      if (!e.isIntersecting || played.current) return
      played.current = true
      io.disconnect()
      sweeping.current = true
      const t0 = performance.now()
      setSel(SWEEP.from)
      timer = window.setInterval(() => {
        if (!sweeping.current) { window.clearInterval(timer); return }
        const p = Math.min(1, (performance.now() - t0) / SWEEP.ms)
        setSel(Math.round(SWEEP.from + (1 - (1 - p) ** 3) * (N - 1 - SWEEP.from)))
        if (p >= 1) { sweeping.current = false; window.clearInterval(timer) }
      }, SWEEP.tick)
    }, { threshold: 0.4 })
    io.observe(el)
    return () => { io.disconnect(); window.clearInterval(timer) }
  }, [])

  // 星图上点亮星：对应的格子描边闪 1.2 秒
  useEffect(() => {
    if (!flash) return
    setFlashKey(flash.key)
    const t = window.setTimeout(() => setFlashKey(null), 1200)
    return () => window.clearTimeout(t)
  }, [flash])

  const day = DAYS[Math.min(sel, N - 1)] ?? DAYS[N - 1], prev = DAYS[Math.min(sel, N - 1) - 1]
  const last = DAYS[N - 1]
  const noData = !!last && (last.missing || [last.turnover, last.up, last.limit_up, last.broken].every((v) => v == null))
  const note = gapNote(DAYS.map((x) => ({ trade_date: x.d, missing: x.missing })))
  const series = useMemo(() => ({
    turnover: DAYS.map((x) => x.turnover), ratio: DAYS.map((x) => x.ratio), limitUp: DAYS.map((x) => x.limit_up), seal: DAYS.map((x) => x.seal),
  }), [DAYS])
  const hasShare = DAYS.some((x) => x.up_share != null)
  // 上涨部分缺数的日子：整根按总额画、不标红（不补 0），悬停写「当日数据暂缺」
  const chartData = useMemo(() => DAYS.map((x) => ({ d: x.d, up: x.limit_up, down: x.limit_down, broken: x.broken, turnover: x.turnover, ratio: x.ratio == null ? null : x.ratio * 100,
    upTurn: x.turnover != null && x.up_share != null ? Math.round(x.turnover * x.up_share) : null,
    restTurn: x.turnover != null && x.up_share != null ? Math.round(x.turnover * (1 - x.up_share)) : null,
    // 上涨部分缺数：整根用浅色画总额，单列一项图例，不算进「其余」
    noSplit: x.turnover != null && x.up_share == null ? x.turnover : null })), [DAYS])
  const hasNoSplit = hasShare && DAYS.some((x) => x.turnover != null && x.up_share == null)
  const upTurnText = (x: ReviewDay) => (!hasShare ? '' : x.turnover != null && x.up_share != null ? `上涨股成交 ${int(x.turnover * x.up_share)} 亿（${pct1(x.up_share)}）` : `上涨股成交 ${DAY_GAP}`)
  const tile = (k: TileKey) => cn('transition-shadow', flashKey === k && 'tile-flash')
  const tiles: { key: TileKey; node: React.ReactNode }[] = [
    { key: 'turnover', node: <TrendTile label="三市成交额" unit="亿元" value={day.turnover} format={{ maximumFractionDigits: 0 }} color="var(--c-viz-1)" delay={0.1}
      sub={day.turnover == null ? DAY_GAP : join(diffText(day.turnover, prev?.turnover), upTurnText(day))} series={series.turnover} hover={sel} onHover={pick} className={tile('turnover')} /> },
    { key: 'upRatio', node: <TrendTile label="上涨占比" value={day.ratio} format={PCT} color="var(--c-series-2)" delay={0.18}
      sub={day.ratio == null ? DAY_GAP : join(day.up != null ? `上涨 ${int(day.up)} 家` : '', day.down != null ? `下跌 ${int(day.down)} 家` : '')} series={series.ratio} hover={sel} onHover={pick} className={tile('upRatio')} /> },
    { key: 'limitUp', node: <TrendTile label="涨停" unit="只" value={day.limit_up} format={{ maximumFractionDigits: 0 }} tone="up" color="var(--c-up)" delay={0.26}
      sub={join(diffText(day.limit_up, prev?.limit_up), day.limit_down != null ? `跌停 ${int(day.limit_down)} 只` : '')} series={series.limitUp} hover={sel} onHover={pick} className={tile('limitUp')} /> },
    { key: 'seal', node: <TrendTile label="封板率" value={day.seal} format={PCT} color="var(--c-series-3)" delay={0.34}
      sub={day.seal == null ? DAY_GAP : day.broken != null ? `炸板 ${int(day.broken)} 只` : ''} series={series.seal} hover={sel} onHover={pick} className={tile('seal')} /> },
  ]

  if (!N) return null
  return (
    <div ref={cardRef} onPointerDownCapture={stop} onKeyDownCapture={stop}
      className={cn('rounded-[var(--r-4)] border border-[var(--c-line)] bg-[var(--c-surface)] p-6 shadow-[var(--shadow-2)] max-sm:p-4', className)}>
      {noData && <p role="status" className="mb-3 text-sm text-ink-3">{NO_DATA}</p>}
      {/* 第一行：日期 */}
      <div className="flex items-end gap-6 max-[759px]:flex-col max-[759px]:items-stretch max-[759px]:gap-4">
        <div className="flex min-w-[210px] flex-col gap-1">
          <span className="text-xs text-ink-3">回看日期</span>
          <div className="flex items-baseline gap-2">
            <span className="num-display text-[28px] leading-none" aria-live="polite">{day.d}</span>
            <span className="text-[13px] text-ink-3">{weekday(day.d)}</span>
          </div>
          <button type="button" onClick={() => { stop(); setSel(N - 1) }}
            className={cn('mt-1 h-6 self-start rounded-[var(--r-2)] border border-[var(--c-line-strong)] px-2 text-xs text-ink-2 hover:bg-surface-hover hover:text-foreground', sel === N - 1 && 'invisible')}
            tabIndex={sel === N - 1 ? -1 : 0}>回到最新一日</button>
        </div>
        <div className="ml-auto w-full max-w-[640px] max-[759px]:ml-0">
          <Scrubber value={sel} min={0} max={N - 1} step={1} ticks={0} label="回看日期" valueText={`${day.d} ${weekday(day.d)}`} onValueChange={pick} onInteract={stop} />
          <div className="mt-1.5 flex justify-between text-[11px] text-ink-3"><span className="tnum">{RANGE.start}</span><span className="tnum">{RANGE.end}</span></div>
        </div>
      </div>

      {/* 第二行：四个格子，共用选中的那一天 */}
      <div className="mt-5 grid grid-cols-4 gap-3 max-[759px]:grid-cols-2">{tiles.map((t) => <Fragment key={t.key}>{t.node}</Fragment>)}</div>

      {/* 第三行：对比图 */}
      <div className="mt-5">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
          <HaloSegmented items={COMPARE} value={cmp} onValueChange={(v) => setCmp(v as Compare)} translucent={false} />
          <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-ink-3" aria-label="图例">
            {(cmp === 'flow' && hasShare ? [...FLOW_SPLIT_LEGEND, ...(hasNoSplit ? [{ label: '上涨部分暂缺', color: NO_SPLIT }] : [])] : LEGEND[cmp]).map((l) => <li key={l.label} className="flex items-center gap-1.5"><i className="inline-block size-2 rounded-[2px]" style={{ background: l.color }} />{l.label}</li>)}
          </ul>
        </div>
        {cmp === 'limit' ? (
          <SeriesChart data={chartData} xKey="d" height={narrow ? 200 : 240} markX={day.d} onHover={pick} xTickFormat={(v) => String(v).slice(5)} valueFormat={int}
            series={[{ key: 'up', label: '涨停（只）', color: 'var(--c-up)' }, { key: 'down', label: '跌停（只）', color: 'var(--c-down)' }, { key: 'broken', label: '炸板（只）', color: 'var(--c-series-4)' }]} />
        ) : (
          <SeriesChart data={chartData} xKey="d" height={narrow ? 200 : 240} markX={day.d} onHover={pick} xTickFormat={(v) => String(v).slice(5)} valueFormat={int}
            rightDomain={[0, 100]} rightFormat={(v) => `${Math.round(v * 10) / 10}%`}
            series={hasShare
              ? [{ key: 'upTurn', label: '上涨股成交（亿元）', color: 'var(--c-up)', type: 'bar', stackId: 't' }, { key: 'restTurn', label: '其余成交（亿元）', color: 'var(--c-viz-1)', type: 'bar', stackId: 't' },
                { key: 'noSplit', label: '成交额（上涨部分暂缺，亿元）', color: NO_SPLIT, type: 'bar', stackId: 't' },
                { key: 'ratio', label: '上涨占比', color: 'var(--c-series-2)', yAxisId: 'right' }]
              : [{ key: 'turnover', label: '成交额（亿元）', color: 'var(--c-viz-1)', type: 'bar' }, { key: 'ratio', label: '上涨占比', color: 'var(--c-series-2)', yAxisId: 'right' }]} />
        )}
      </div>

      <div className="mt-4 flex flex-wrap items-center justify-between gap-x-6 gap-y-2 border-t border-[var(--c-line)] pt-4 text-xs text-ink-3">
        {footer ?? <p>{RANGE.start} 至 {RANGE.end}，共 {RANGE.n} 个交易日。涨跌家数、上涨占比、成交额是沪深京全部 A 股（含 ST）；涨停、跌停、炸板只含沪深 A 股，不含 ST、北交所。缺数的日子留空，不补 0。</p>}
        {note && <p>{note}</p>}
      </div>
    </div>
  )
}
