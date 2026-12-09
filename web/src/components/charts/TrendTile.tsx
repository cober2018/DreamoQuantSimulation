import { useState } from 'react'
import NumberFlow from '@number-flow/react'
import { cn } from '@/lib/utils'
import { TrendSpark } from './TrendSpark'
import { GAP_TEXT, shortDate } from './HoverTip'

// 「标签 + 大数字 + 较前一日 + 历史曲线」的标准格子。
// 同一面板里的多个格子共用 hover，移到任意一条曲线上，所有格子一起回看同一日（hover 和 onHover 由外层持有）。
// 外层没接 hover 但给了 dates 时，格子自己回看：大数字换成那一天的序列值（ZS-166：每张有曲线的卡都能悬停）。
// 给了 dates 时，回看那一天的日期写在右上角单位前面（数值看大数字）；回看到缺数的日子，大数字写「暂缺」、不带单位（右上角只留日期），不显示成 0。
// 不在曲线上方浮标签（窄屏会盖住「较前一日」），也不写进下面那一行（换行会把曲线挤下去、指针下的日子跟着变）。
// 红涨绿跌只用于带方向的数（tone），占比、分位、标准分不传 tone。
interface Props {
  label: string
  value?: number | null
  /** NumberFlow 的数字格式；传 text 时不用 */
  format?: Parameters<typeof NumberFlow>[0]['format']
  /** 自定义文本（例如「3 板」），优先于 value */
  text?: string
  unit?: string
  tone?: 'up' | 'down'
  sub?: string
  series?: (number | null | undefined)[]
  /** 与 series 等长的日期：回看时把那一天写在右上角 */
  dates?: (string | null | undefined)[]
  color?: string
  hover?: number | null
  onHover?: (i: number | null) => void
  muted?: boolean
  delay?: number
  className?: string
}

export function TrendTile({ label, value, format, text, unit, tone, sub, series, dates, color = 'var(--c-viz-1)', hover = null, onHover, muted, delay = 0.3, className }: Props) {
  const [own, setOwn] = useState<number | null>(null)
  // 自己回看：外层没接 hover、有曲线也有日期
  const self = !onHover && !!dates && !!series
  const at = self ? own : hover
  const ownVal = self && own != null ? series![own] : undefined
  const shownValue = self && own != null ? (ownVal ?? null) : value
  const shownText = self && own != null ? undefined : text
  // 回看某一天、那一天没有值：写「暂缺」，和「—」（从来没有值）区分开
  const gap = at != null && shownText == null && shownValue == null
  const toneClass = tone === 'up' ? 'text-up' : tone === 'down' ? 'text-down' : ''
  const day = at != null && dates ? shortDate(dates[at]) : ''
  const subText = self && own != null ? '' : sub
  return (
    <div className={cn('rounded-md border bg-background/50 p-3', className)}>
      <div className="flex items-baseline justify-between text-xs text-ink-3"><span>{label}</span>{(unit || day) && <span className="tnum shrink-0 pl-2">{day && <span data-tile-day className="text-foreground">{day}</span>}{day && unit && !gap ? ' · ' : ''}{gap ? '' : unit}</span>}</div>
      <div className={cn('num-display mt-1 text-[26px] leading-none', toneClass, (muted || gap) && 'text-ink-3')}>
        {shownText != null ? shownText : gap ? <span className="text-base">{GAP_TEXT}</span> : shownValue == null ? '—' : <NumberFlow value={shownValue} format={format} />}
      </div>
      <div className="tnum mt-1 min-h-4 text-[11px] text-ink-3">{subText}</div>
      {series && series.length > 1 && (
        <div className="mt-1">
          <TrendSpark values={series} height={44} color={color} hover={at} onHover={self ? setOwn : onHover} delay={delay} label={`${label}近 ${series.length} 日走势`} />
        </div>
      )}
    </div>
  )
}
