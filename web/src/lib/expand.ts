// ZW-7：「展开全部 / 收起」的共用做法。
// 展开：新条目在原列表末尾按顺序淡入（前 20 个间隔 20ms，后面的一起）；下方内容用 FLIP 平移让位（各组件 layout + layoutDependency）。
// 收起：多出来的条目先一起淡出 150ms，再收起；同时滚动补偿，让点的那个按钮留在屏幕原处。
// 减弱动态效果：不位移、不错开，只淡入 150ms；收起直接收，按钮照样留在原处（这是方位，不是动画）。
import { flushSync } from 'react-dom'

export const APPEAR_WINDOW = 600            // 点展开后这么久内挂载的条目才做入场（之后的数据刷新不做）
export const FADE_OUT_MS = 150
const reduced = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches

/** 新条目第 k 个（从 0 数）的入场：类名和延迟 */
export function appear(k: number, step = 20) {
  return { className: 'expand-in', style: { animationDelay: `${Math.min(k, 20) * step}ms` } }
}

/** 收起：先让多出来的淡出（setFading(true)），再在同一次更新里收起并补偿滚动，按钮留在原处 */
export function collapseKeeping(button: HTMLElement | null, setFading: (v: boolean) => void, apply: () => void) {
  const run = () => {
    const y0 = button?.getBoundingClientRect().top
    flushSync(() => { apply(); setFading(false) })
    if (button && y0 != null && button.isConnected) {
      const dy = button.getBoundingClientRect().top - y0
      if (Math.abs(dy) > 0.5) window.scrollBy({ top: dy, behavior: 'instant' })
    }
  }
  if (reduced()) { run(); return }
  setFading(true)
  window.setTimeout(run, FADE_OUT_MS)
}
