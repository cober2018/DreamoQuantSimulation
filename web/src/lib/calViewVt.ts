// ZW-8：日历「日 / 月」切换。同文档 View Transition：
// - 选中框（cal-sel）从日条里的位置飞到月历格子里（反之亦然）。框由转场组本身画（边框、底色），
//   组动画改的是宽高不是缩放，所以 1px 边框全程不变粗；两边底色同一个主题色，飞行中不跳色；
// - 日条 / 月历（cal-view）旧的 30% 前淡出、新的 50% 起淡入；下面的当日事件（cal-list）从旧位置平移到新位置；
// - 页面其余部分（含分段控件）仍在 ZW-2 的 page 组里互补交替，新旧相同的地方看不出变化。
// 选中日期不在新视图里（月历翻到了别的月份）时，框跟旧视图一起淡出，不飞向空处。
// 日期数字两边写法不同（日条「09-09」、月历「9」），不是同一段文字，不飞，随视图交叉淡化。
// 减弱动态效果：不飞框，只做 150ms 交叉淡化。
import { flushSync } from 'react-dom'

const reduced = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches

export function switchCalView(apply: () => void) {
  if (!('startViewTransition' in document)) { apply(); return }
  const root = document.documentElement
  const from = reduced() ? null : document.querySelector<HTMLElement>('[data-cal-sel]')
  if (from) from.style.viewTransitionName = 'cal-sel'
  root.dataset.vtCal = ''
  root.style.setProperty('--nav-old-dy', '0px')      // 页面不滚动；清掉上次侧栏切页留下的位移
  delete root.dataset.navDir
  const vt = document.startViewTransition(() => {
    flushSync(apply)
    if (from) from.style.viewTransitionName = ''
    const to = reduced() ? null : document.querySelector<HTMLElement>('[data-cal-sel]')
    if (to) to.style.viewTransitionName = 'cal-sel'
    else if (from) root.dataset.calNobox = ''
  })
  vt.finished.finally(() => {
    delete root.dataset.vtCal
    delete root.dataset.calNobox
    document.querySelectorAll<HTMLElement>('[data-cal-sel]').forEach((e) => { e.style.viewTransitionName = '' })
  })
}
