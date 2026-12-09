import { useState, type PointerEvent } from 'react'
import { motion } from 'motion/react'
import { HoverTip, shortDate, tipValue } from './HoverTip'

// 迷你柱：一组等宽柱依次长出，所有柱同一配色（12-05 用户要求：最新一日不加重，免得看错上涨股成交占比）。缺数的日子不画成 0：留一个灰色虚线占位（12-03）
// parts：每根柱里标红的比例（0–1，如上涨个股成交额占比），缺数的日子不标（12-03 用户要求）
// line：和柱子同一刻度的一条线（如 20 日均值，12-04 用户要求），缺值处断开
// dates：与 values 等长的日期，给了才能悬停；悬停时显示「日期 数值 单位」，再按 tipParts 补几项（如 20 日均值），缺数写「暂缺」（ZS-166）
export function MiniBars({ values, parts, line, lineColor = 'var(--c-series-1)', height = 48, label, dates, tipFormat = (v) => v.toFixed(2), tipExtra, onHover }: {
  values: (number | null | undefined)[]; parts?: (number | null | undefined)[]; line?: (number | null | undefined)[]; lineColor?: string; height?: number; label?: string
  dates?: (string | null | undefined)[]; tipFormat?: (v: number) => string; tipExtra?: (i: number) => string
  /** 悬停到第几根柱子告诉外层（卡片的大数字跟着换），移开为 null */
  onHover?: (i: number | null) => void
}) {
  const [hover, setHover] = useState<number | null>(null)
  const [w, setW] = useState(0)
  const pts = values.map((v) => (v != null && Number.isFinite(v) ? v : null))
  const lineVals = (line || []).filter((v): v is number => v != null && Number.isFinite(v))
  const max = Math.max(...pts.map((v) => v ?? 0), ...lineVals, 1)
  // 线按柱子中心取横坐标，连续有值的点连成一段
  const segs: string[] = []
  let cur: string[] = []
  ;(line || []).forEach((v, i) => {
    if (v == null || !Number.isFinite(v)) { if (cur.length > 1) segs.push(cur.join(' ')); cur = []; return }
    cur.push(`${(((i + 0.5) / pts.length) * 100).toFixed(2)},${(100 - (v / max) * 100).toFixed(2)}`)
  })
  if (cur.length > 1) segs.push(cur.join(' '))
  const move = (e: PointerEvent<HTMLDivElement>) => {
    const r = e.currentTarget.getBoundingClientRect()
    setW(r.width)
    const i = Math.max(0, Math.min(pts.length - 1, Math.floor(((e.clientX - r.left) / r.width) * pts.length)))
    setHover(i)
    onHover?.(i)
  }
  return (
    <div role="img" aria-label={label || `近 ${pts.length} 日`} className={`relative flex items-end gap-[2px] ${dates ? 'cursor-crosshair' : ''}`} style={{ height, touchAction: dates ? 'pan-y' : undefined }}
      onPointerMove={dates ? move : undefined} onPointerLeave={dates ? () => { setHover(null); onHover?.(null) } : undefined}>
      {dates && hover != null && (
        <HoverTip x={((hover + 0.5) / pts.length) * w} width={w}>
          {shortDate(dates[hover])} {tipValue(pts[hover], tipFormat)}{pts[hover] != null && tipExtra ? tipExtra(hover) : ''}
        </HoverTip>
      )}
      {segs.length > 0 && (
        <svg className="pointer-events-none absolute inset-0 z-10 h-full w-full overflow-visible" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden>
          {segs.map((p, k) => <polyline key={k} points={p} fill="none" stroke={lineColor} strokeWidth={1.5} strokeLinejoin="round" strokeLinecap="round" vectorEffect="non-scaling-stroke" />)}
        </svg>
      )}
      {pts.map((v, i) => v == null ? (
        <span key={i} title={dates ? undefined : '当日数据暂缺'} className={`min-w-0 flex-1 self-end rounded-[1px] border border-dashed ${hover === i ? 'border-[var(--c-ink-3)]' : 'border-[var(--c-line-strong)]'}`} style={{ height: '30%' }} />
      ) : (
        <motion.span key={i} className="relative min-w-0 flex-1 origin-bottom overflow-hidden rounded-[1px]"
          style={{ height: `${Math.max((v / max) * 100, 2)}%`, background: `color-mix(in oklab, var(--c-viz-1) ${hover === i ? 45 : 20}%, transparent)` }}
          initial={{ scaleY: 0 }} animate={{ scaleY: 1 }} transition={{ delay: 0.15 + i * 0.008, duration: 0.45, ease: [0.22, 1, 0.36, 1] }} >
          {parts?.[i] != null && Number.isFinite(parts[i]) && <span className="absolute inset-x-0 bottom-0" style={{ height: `${Math.min(1, Math.max(0, parts[i] as number)) * 100}%`, background: 'color-mix(in oklab, var(--c-up) 55%, transparent)' }} />}
        </motion.span>
      ))}
    </div>
  )
}
