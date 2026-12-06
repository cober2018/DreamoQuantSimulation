import { useEffect, useId, useRef, useState, type PointerEvent } from 'react'
import { motion } from 'motion/react'
import { HoverTip, shortDate, tipValue } from './HoverTip'

// 迷你走势：线从左到右画出，末端的金色星点表示最新一日。不带坐标轴。
// 缺数的日子留在原位、线在那里断开，不把前后两天连起来（ZS-166）。
// 给了 dates 时可以悬停：指针（手机上按住滑动）所在那一天显示「日期 数值 单位」，缺数写「暂缺」
interface Props {
  values: (number | null | undefined)[]; width: number; height: number; stroke?: string; area?: boolean; delay?: number; label?: string
  /** 与 values 等长的日期；给了才能悬停 */
  dates?: (string | null | undefined)[]
  /** 悬停标签里数值的写法（含单位）；不传按两位小数 */
  tipFormat?: (v: number) => string
}

const ok = (v: number | null | undefined): v is number => v != null && Number.isFinite(v)

export function Sparkline({ values, width, height, stroke = 'var(--c-viz-1)', area = false, delay = 0, label, dates, tipFormat = (v) => v.toFixed(2) }: Props) {
  const gid = `sp${useId().replace(/[^a-zA-Z0-9]/g, '')}`
  const [hover, setHover] = useState<number | null>(null)
  const n = values.length
  const pts = values.filter(ok)
  if (pts.length < 2 || width <= 0) return null
  const min = Math.min(...pts), span = Math.max(...pts) - min || 1, pad = 5
  const x = (i: number) => pad + (i / (n - 1)) * (width - pad * 2)
  const y = (v: number) => pad + (1 - (v - min) / span) * (height - pad * 2)
  let line = '', pen = false
  values.forEach((v, i) => { if (!ok(v)) { pen = false; return } line += `${pen ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`; pen = true })
  let last = n - 1
  while (last > 0 && !ok(values[last])) last--
  const ex = x(last), ey = y(values[last] as number)
  const whole = pts.length === n
  const interactive = !!dates
  const move = (e: PointerEvent<HTMLSpanElement>) => {
    const r = e.currentTarget.getBoundingClientRect()
    setHover(Math.max(0, Math.min(n - 1, Math.round(((e.clientX - r.left - pad) / (r.width - pad * 2)) * (n - 1)))))
  }
  const hv = hover != null ? values[hover] : null
  return (
    <span className={interactive ? 'relative inline-block cursor-crosshair align-middle' : 'inline-block align-middle'} style={{ width, height, touchAction: interactive ? 'pan-y' : undefined }}
      onPointerMove={interactive ? move : undefined} onPointerLeave={interactive ? () => setHover(null) : undefined}>
      {interactive && hover != null && <HoverTip x={x(hover)} width={width}>{shortDate(dates![hover])} {tipValue(hv, tipFormat)}</HoverTip>}
      <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="img" aria-label={label || `近 ${pts.length} 日走势`} className="block overflow-visible">
        {area && whole && (
          <>
            <defs><linearGradient id={gid} x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor={stroke} stopOpacity="0.12" /><stop offset="1" stopColor={stroke} stopOpacity="0" /></linearGradient></defs>
            <motion.path d={`${line}L${ex.toFixed(1)},${height}L${x(0).toFixed(1)},${height}Z`} fill={`url(#${gid})`} initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ delay: delay + 0.5, duration: 0.6 }} />
          </>
        )}
        <motion.path d={line} fill="none" stroke={stroke} strokeWidth={1.5} strokeLinecap="round" strokeLinejoin="round"
          initial={{ pathLength: 0 }} animate={{ pathLength: 1 }} transition={{ duration: 0.9, delay, ease: 'easeOut' }} />
        {hover == null ? (
          <>
            <circle className="star-pulse" cx={ex} cy={ey} r={3} fill="var(--c-accent)" />
            <motion.circle cx={ex} cy={ey} r={2.6} fill="var(--c-accent)" stroke="var(--c-surface)" strokeWidth={1}
              initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ delay: delay + 0.85, duration: 0.2 }} />
          </>
        ) : (
          <>
            <line x1={x(hover)} x2={x(hover)} y1={0} y2={height} stroke="var(--c-line-strong)" strokeWidth={1} strokeDasharray="2 3" />
            {ok(hv) && <circle cx={x(hover)} cy={y(hv)} r={3} fill="var(--c-accent)" stroke="var(--c-surface)" strokeWidth={1.2} />}
          </>
        )}
      </svg>
    </span>
  )
}

// 跟随容器宽度的迷你走势（用在大卡片里）
export function FluidSparkline(props: Omit<Props, 'width'>) {
  const ref = useRef<HTMLDivElement>(null)
  const [w, setW] = useState(0)
  useEffect(() => {
    const el = ref.current
    if (!el) return
    const ro = new ResizeObserver(() => setW(el.clientWidth))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])
  return <div ref={ref} style={{ height: props.height }}>{w > 0 && <Sparkline {...props} width={w} />}</div>
}
