// ZW-5：对话框从触发按钮「长出来」，关闭时缩回按钮。
// 对话框一开始就按最终尺寸渲染，用 clip-path 把可见区域裁成按钮那么大的矩形（圆角取按钮的），
// 同时整体平移到按钮的位置；动画到不裁剪、不平移。不缩放，圆角和边框始终是真的。
// 触发元素：捕获阶段记下最近一次按下的按钮或链接（1 秒内有效），键盘打开时用当前焦点元素；
// 找不到、不在视口内、减弱动态效果时不设标记，退回原来的淡入淡出。Radix 的焦点管理不动。
let last: { el: HTMLElement; t: number } | null = null
const pick = (t: EventTarget | null) => (t instanceof Element ? t.closest<HTMLElement>('button, a, [role="button"], [role="menuitem"]') : null)
if (typeof document !== 'undefined') {
  document.addEventListener('pointerdown', (e) => { const el = pick(e.target); if (el) last = { el, t: performance.now() } }, true)
  document.addEventListener('keydown', (e) => {
    if (e.key !== 'Enter' && e.key !== ' ') return
    const el = pick(document.activeElement)
    if (el) last = { el, t: performance.now() }
  }, true)
}

const reduced = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches
const inView = (r: DOMRect) => r.width > 0 && r.height > 0 && r.top >= 0 && r.left >= 0 && r.bottom <= window.innerHeight && r.right <= window.innerWidth
const radius = (el: Element) => getComputedStyle(el).borderTopLeftRadius || '0px'

// 按触发元素和对话框当前位置写变量；触发元素不可用时返回 false
function place(content: HTMLElement, trigger: HTMLElement | null): boolean {
  if (!trigger || !trigger.isConnected || reduced()) return false
  const r = trigger.getBoundingClientRect()
  if (!inView(r)) return false
  const c = content.getBoundingClientRect()
  const w = Math.min(r.width, c.width), h = Math.min(r.height, c.height)
  const s = content.style
  s.setProperty('--dlg-ix', `${(c.width - w) / 2}px`)
  s.setProperty('--dlg-iy', `${(c.height - h) / 2}px`)
  s.setProperty('--dlg-dx', `${r.left + r.width / 2 - (c.left + c.width / 2)}px`)
  s.setProperty('--dlg-dy', `${r.top + r.height / 2 - (c.top + c.height / 2)}px`)
  s.setProperty('--dlg-r0', radius(trigger))
  s.setProperty('--dlg-r1', radius(content))
  return true
}

const triggers = new WeakMap<HTMLElement, HTMLElement | null>()

/** 对话框内容的 ref：挂载时（焦点还没移进对话框）定起点；data-state 变成 closed 时按按钮当时的位置定终点 */
export function attachOrigin(content: HTMLElement | null) {
  if (!content || triggers.has(content)) return
  const recent = last && performance.now() - last.t < 1000 && last.el.isConnected ? last.el : null
  const active = document.activeElement instanceof HTMLElement && document.activeElement !== document.body ? document.activeElement : null
  const trigger = recent || active
  triggers.set(content, trigger)
  if (place(content, trigger)) content.dataset.dlgOrigin = ''
  new MutationObserver(() => {
    if (content.dataset.state !== 'closed') return
    // Radix 打开模态框时把 body 设成不接收点击，要等退出动画放完、卸载后才恢复；收起途中先恢复，
    // 不锁输入（马上再点按钮能打开）。卸载时 Radix 仍按它记下的原值复原
    document.body.style.pointerEvents = ''
    if (place(content, triggers.get(content) || null)) content.dataset.dlgOrigin = ''
    else delete content.dataset.dlgOrigin
  }).observe(content, { attributes: true, attributeFilter: ['data-state'] })
}

/** 关闭后把焦点还给触发按钮：这些对话框多是代码里打开的（没有 Radix Trigger），Radix 自己还不回去 */
export function returnFocus(content: HTMLElement | null, e: Event) {
  const t = content ? triggers.get(content) : null
  if (!t || !t.isConnected) return
  e.preventDefault()
  t.focus({ preventScroll: true })
}
