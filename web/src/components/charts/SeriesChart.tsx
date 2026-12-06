import { Area, Bar, CartesianGrid, Cell, ComposedChart, Line, ReferenceArea, ReferenceLine, XAxis, YAxis } from 'recharts'
import { GAP_TEXT } from './HoverTip'
import { ChartContainer, ChartTooltip, ChartTooltipContent, type ChartConfig } from '@/components/ui/chart'

// 通用时间序列图：线 / 面积 / 柱可以叠在一起，右轴给量纲不同的序列用。缺值不连线、不补 0。
export interface SeriesDef {
  key: string
  label: string
  color: string
  type?: 'line' | 'area' | 'bar'
  yAxisId?: 'left' | 'right'
  /** 柱按正负着色：正红负绿（只用于带方向的数） */
  signColor?: boolean
  /** 聚焦时其余线调淡、聚焦线加粗 */
  opacity?: number
  width?: number
  /** 同一个 stackId 的柱叠在一起（如成交额里「上涨股成交」+「其余」） */
  stackId?: string
}
interface Props {
  data: Record<string, any>[]
  xKey: string
  series: SeriesDef[]
  height?: number
  yDomain?: [number | 'auto', number | 'auto']
  rightDomain?: [number | 'auto', number | 'auto']
  refLines?: { y: number; label?: string }[]
  /** 水平色带（如标准分 ±1 的平常范围） */
  bands?: { y1: number; y2: number }[]
  /** 指针在第几个点上；离开时为 null（用于和别的图共用回看） */
  onHover?: (index: number | null) => void
  valueFormat?: (v: number) => string
  /** 坐标轴刻度的格式；不传则同 valueFormat（提示框用 valueFormat 保留更多小数） */
  axisFormat?: (v: number) => string
  rightFormat?: (v: number) => string
  xTickFormat?: (v: any) => string
  yUnit?: string
  /** 在该横坐标画一条金色竖虚线（首页演示用：标出选中的那一天） */
  markX?: string | number | null
  /** 线的末端写上名字（多条线、不超过 4 条时用）；名字太挤时上下错开 */
  endLabels?: boolean
  /** 指针移到末端名字上时告诉页面聚焦哪条线，移开为 null */
  onFocusKey?: (key: string | null) => void
}

const defaultFmt = (v: number) => v.toLocaleString('zh-CN', { maximumFractionDigits: 2 })

export function SeriesChart({ data, xKey, series, height = 220, yDomain, rightDomain, refLines, bands, onHover, valueFormat = defaultFmt, axisFormat, rightFormat, xTickFormat, yUnit, markX, endLabels, onFocusKey }: Props) {
  const config = Object.fromEntries(series.map((s) => [s.key, { label: s.label, color: s.color }])) as ChartConfig
  const hasRight = series.some((s) => s.yAxisId === 'right')
  const stacked = new Set(series.filter((s) => s.stackId).map((s) => s.key))
  const rightKeys = new Set(series.filter((s) => s.yAxisId === 'right').map((s) => s.key))
  const tick = { fill: 'var(--c-ink-3)', fontSize: 11 }
  // 末端名字：每条线最后一个有值的点；同一次渲染里按序号错开，间距不到 12px 就往下挪
  const lastIdx = (key: string) => { for (let i = data.length - 1; i >= 0; i--) if (data[i]?.[key] != null) return i; return -1 }
  const placed: number[] = []
  const endLabel = (s: SeriesDef) => (p: { index?: number; x?: number | string; y?: number | string }) => {
    if (p.index !== lastIdx(s.key) || p.x == null || p.y == null) return null
    let y = Number(p.y)
    while (placed.some((q) => Math.abs(q - y) < 12)) y += 12
    placed.push(y)
    return (
      <g key={`end-${s.key}`} style={{ cursor: onFocusKey ? 'default' : undefined }}
        onMouseEnter={onFocusKey ? () => onFocusKey(s.key) : undefined} onMouseLeave={onFocusKey ? () => onFocusKey(null) : undefined}>
        <line x1={Number(p.x) + 4} x2={Number(p.x) + 12} y1={y} y2={y} stroke={s.color} strokeWidth={2} strokeLinecap="round" opacity={s.opacity ?? 1} />
        <text x={Number(p.x) + 15} y={y} dy="0.35em" fontSize={11} fill="var(--c-ink-2)" opacity={s.opacity != null && s.opacity < 1 ? 0.5 : 1}>{s.label}</text>
      </g>
    )
  }
  const endPad = endLabels ? Math.max(...series.filter((s) => (s.type ?? 'line') === 'line').map((s) => s.label.length), 0) * 11 + 20 : 0
  return (
    <ChartContainer config={config} className="aspect-auto w-full" style={{ height }}>
      <ComposedChart data={data} margin={{ top: 8, right: (hasRight ? 0 : 4) + endPad, bottom: 0, left: 0 }} barCategoryGap="22%"
        onMouseMove={onHover ? (st: any) => { const i = Number(st?.activeTooltipIndex); onHover(Number.isFinite(i) ? i : null) } : undefined}
        onMouseLeave={onHover ? () => onHover(null) : undefined}>
        <CartesianGrid vertical={false} stroke="var(--c-line)" strokeDasharray="2 4" />
        <XAxis dataKey={xKey} tickLine={false} axisLine={false} tickMargin={8} minTickGap={40} tickFormatter={xTickFormat} tick={tick} />
        <YAxis yAxisId="left" tickLine={false} axisLine={false} width={48} domain={yDomain} tickFormatter={axisFormat ?? valueFormat} tick={tick} unit={yUnit} />
        {hasRight && <YAxis yAxisId="right" orientation="right" tickLine={false} axisLine={false} width={48} domain={rightDomain} tickFormatter={rightFormat ?? axisFormat ?? valueFormat} tick={tick} />}
        <ChartTooltip filterNull={false} cursor={{ stroke: 'var(--c-line-strong)', strokeDasharray: '2 3' }}
          content={(tp: any) => {
            // recharts 默认把空值从提示里删掉，整天缺数时提示框干脆不出现，看起来像图坏了（ZS-166）。
            // 所以关掉 filterNull 自己筛：整天缺数写「日期 当日数据暂缺」；只缺其中几条时照常列出，缺的那条写「暂缺」；
            // 叠柱里按设计为空的那一段（如成交额「上涨部分缺数」那一列平时为空）不列
            const row = tp.active ? data.find((r) => r[xKey] === tp.label) : null
            if (row && series.every((x) => typeof row[x.key] !== 'number')) {
              return (
                <div data-tip-gap className="grid min-w-[8rem] gap-1.5 rounded-lg border border-border/50 bg-background px-2.5 py-1.5 text-xs shadow-xl">
                  <div className="font-medium">{xTickFormat ? xTickFormat(tp.label) : String(tp.label)}</div>
                  <div className="text-muted-foreground">当日数据{GAP_TEXT}</div>
                </div>
              )
            }
            const payload = (tp.payload || []).filter((e: any) => e.value != null || !stacked.has(String(e.dataKey)))
            return <ChartTooltipContent {...tp} payload={payload} hideIndicator labelFormatter={(l) => (xTickFormat ? xTickFormat(l) : String(l))}
            formatter={(value, name, item) => (
              <div className="flex w-full items-center gap-2">
                <i className="size-2 shrink-0 rounded-[2px]" style={{ background: (item as any).color }} />
                <span className="text-muted-foreground">{config[String(name)]?.label ?? name}</span>
                <span className="tnum ml-auto pl-3 font-medium">{typeof value === 'number' ? (rightKeys.has(String(name)) && rightFormat ? rightFormat(value) : valueFormat(value)) : <span className="font-normal text-muted-foreground">{GAP_TEXT}</span>}</span>
              </div>
            )} />
          }} />
        {bands?.map((b) => <ReferenceArea key={`${b.y1}-${b.y2}`} yAxisId="left" y1={b.y1} y2={b.y2} fill="var(--c-ink-3)" fillOpacity={0.1} ifOverflow="extendDomain" />)}
        {refLines?.map((r) => (
          <ReferenceLine key={r.y} yAxisId="left" y={r.y} stroke="var(--c-line-strong)" strokeDasharray="4 4"
            label={r.label ? { value: r.label, position: 'insideTopRight', fill: 'var(--c-ink-3)', fontSize: 10 } : { value: String(r.y), position: 'insideTopRight', fill: 'var(--c-ink-3)', fontSize: 10 }} />
        ))}
        {markX != null && <ReferenceLine yAxisId="left" x={markX} stroke="var(--c-accent)" strokeDasharray="4 3" strokeWidth={1.5} />}
        {series.map((s) => {
          const id = s.yAxisId ?? 'left'
          if (s.type === 'bar') {
            return (
              <Bar key={s.key} dataKey={s.key} yAxisId={id} stackId={s.stackId} fill={`var(--color-${s.key})`} radius={s.stackId ? 0 : [2, 2, 0, 0]} animationDuration={700}>
                {s.signColor && data.map((d, i) => <Cell key={i} fill={Number(d[s.key]) >= 0 ? 'var(--c-up)' : 'var(--c-down)'} />)}
              </Bar>
            )
          }
          if (s.type === 'area') {
            return <Area key={s.key} dataKey={s.key} yAxisId={id} type="monotone" stroke={`var(--color-${s.key})`} strokeWidth={1.5} fill={`var(--color-${s.key})`} fillOpacity={0.12} dot={false} connectNulls={false} animationDuration={900} />
          }
          // 前后两天都缺数的孤立一天连不成线，画一个小点，不让它在图上消失（12-03 缺数显示）
          const lone = (p: { index: number; cx?: number; cy?: number; key?: string | number | bigint | null }) => {
            const v = (i: number) => (data[i] as Record<string, unknown> | undefined)?.[s.key]
            return v(p.index) != null && v(p.index - 1) == null && v(p.index + 1) == null
              ? <circle key={p.key ?? p.index} cx={p.cx} cy={p.cy} r={2.5} fill={`var(--color-${s.key})`} />
              : <g key={p.key ?? p.index} />
          }
          return <Line key={s.key} dataKey={s.key} yAxisId={id} type="monotone" stroke={`var(--color-${s.key})`} strokeWidth={s.width ?? 1.5} strokeOpacity={s.opacity ?? 1} dot={lone} activeDot={{ r: 3 }} connectNulls={false} animationDuration={900}
            label={endLabels ? endLabel(s) : undefined} />
        })}
      </ComposedChart>
    </ChartContainer>
  )
}
