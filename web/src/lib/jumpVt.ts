// ZW-4：行业页「近期序列与成分股 ↓」。用同文档 View Transition 代替平滑滚动：更新里直接跳到明细，
// 「已选」条里的行业名飞到明细标题里的行业名（同名 sel-name）；旧屏用 --nav-old-dy 留在原处淡出（同 ZW-2）。
// 名字只在这次转场期间给，结束或被打断都清掉。减弱动态效果、不支持时直接跳（ZW-1 的 scrollMotion）。
import { scrollMotion } from './motion'

const reduced = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches

export function jumpToDetail(target: HTMLElement | null, focusEl: () => HTMLElement | null) {
  if (!target) return
  const root = document.documentElement
  const from = document.querySelector<HTMLElement>('[data-sel-name]')
  const to = document.querySelector<HTMLElement>('[data-detail-name]')
  const bar = document.querySelector<HTMLElement>('[data-sel-bar]')
  const done = () => { focusEl()?.focus({ preventScroll: true }) }
  if (reduced() || !('startViewTransition' in document) || !from || !to || !bar) {
    target.scrollIntoView({ behavior: scrollMotion() })
    done()
    return
  }
  const before = window.scrollY
  from.style.viewTransitionName = 'sel-name'
  bar.style.viewTransitionName = 'sel-bar'          // 「已选」条固定在屏幕底部，单独成组，不随旧屏的位移走
  root.dataset.vtJump = ''
  const clear = () => {
    from.style.viewTransitionName = ''
    to.style.viewTransitionName = ''
    bar.style.viewTransitionName = ''
    delete root.dataset.vtJump
  }
  const vt = document.startViewTransition(() => {
    target.scrollIntoView({ behavior: 'instant' })
    root.style.setProperty('--nav-old-dy', `${window.scrollY - before}px`)
    from.style.viewTransitionName = ''
    to.style.viewTransitionName = 'sel-name'
  })
  vt.finished.finally(() => { clear(); done() })
}
