import { motion } from 'motion/react'

// 迷你柱：一组等宽柱依次长出，最后一根（当日）用品牌金。缺数的日子不画成 0：留一个灰色虚线占位（12-03）
// parts：每根柱里标红的比例（0–1，如上涨个股成交额占比），缺数的日子不标（12-03 用户要求）
// line：和柱子同一刻度的一条线（如 20 日均值，12-04 用户要求），缺值处断开
export function MiniBars({ values, parts, line, lineColor = 'var(--c-series-1)', height = 48, label }: { values: (number | null | undefined)[]; parts?: (number | null | undefined)[]; line?: (number | null | undefined)[]; lineColor?: string; height?: number; label?: string }) {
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
  return (
    <div role="img" aria-label={label || `近 ${pts.length} 日`} className="relative flex items-end gap-[2px]" style={{ height }}>
      {segs.length > 0 && (
        <svg className="pointer-events-none absolute inset-0 z-10 h-full w-full overflow-visible" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden>
          {segs.map((p, k) => <polyline key={k} points={p} fill="none" stroke={lineColor} strokeWidth={1.5} strokeLinejoin="round" strokeLinecap="round" vectorEffect="non-scaling-stroke" />)}
        </svg>
      )}
      {pts.map((v, i) => v == null ? (
        <span key={i} title="当日数据暂缺" className="min-w-0 flex-1 self-end rounded-[1px] border border-dashed border-[var(--c-line-strong)]" style={{ height: '30%' }} />
      ) : (
        <motion.span key={i} className="relative min-w-0 flex-1 origin-bottom overflow-hidden rounded-[1px]"
          style={{ height: `${Math.max((v / max) * 100, 2)}%`, background: i === pts.length - 1 ? 'var(--c-accent)' : 'color-mix(in oklab, var(--c-viz-1) 20%, transparent)' }}
          initial={{ scaleY: 0 }} animate={{ scaleY: 1 }} transition={{ delay: 0.15 + i * 0.008, duration: 0.45, ease: [0.22, 1, 0.36, 1] }} >
          {parts?.[i] != null && Number.isFinite(parts[i]) && <span className="absolute inset-x-0 bottom-0" style={{ height: `${Math.min(1, Math.max(0, parts[i] as number)) * 100}%`, background: i === pts.length - 1 ? 'var(--c-up)' : 'color-mix(in oklab, var(--c-up) 55%, transparent)' }} />}
        </motion.span>
      ))}
    </div>
  )
}
