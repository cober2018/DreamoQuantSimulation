import type { ReactNode } from 'react'

// 迷你图共用的悬停标签：「日期 数值 单位」，缺数的日子写「暂缺」（不显示成 0，ZS-166）。
// 放在 position: relative 的容器里；x 是指针所在点的横坐标（像素），标签按容器宽度收在边内。
export const GAP_TEXT = '暂缺'

export const shortDate = (d: unknown) => (typeof d === 'string' && /^\d{4}-\d{2}-\d{2}/.test(d) ? d.slice(5, 10) : d == null ? '' : String(d))

/** 有值时用 format 写成「数值 单位」，缺数写「暂缺」 */
export const tipValue = (v: number | null | undefined, format: (v: number) => string) => (v == null || !Number.isFinite(v) ? GAP_TEXT : format(v))

export function HoverTip({ x, width, children }: { x: number; width: number; children: ReactNode }) {
  // 左半边往右展开，右半边往左展开，避免标签伸出卡片
  const right = x > width / 2
  return (
    <span data-hover-tip role="status" aria-live="polite"
      className="tnum pointer-events-none absolute -top-1 z-20 -translate-y-full whitespace-nowrap rounded-[var(--r-2)] border bg-popover px-1.5 py-0.5 text-[11px] leading-4 text-foreground shadow-sm"
      style={right ? { right: Math.max(0, width - x - 6) } : { left: Math.max(0, x - 6) }}>
      {children}
    </span>
  )
}
