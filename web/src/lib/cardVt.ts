// ZW-3：总览「更多数据」卡片的标题延续成目标页的 h1，返回总览时原路退回。
// 名字只在转场期间给被点的那一张卡（内联 view-transition-name），导航完成、被打断（再点别的卡或侧栏、分块失败）都会清掉，
// 保证任何时候页面里只有一个 card-title，不会因重名让浏览器跳过转场。
let pending: { el: HTMLElement; key: string; paths: string[] } | null = null
let entered: string | null = null      // 从卡片进入的那一页对应的卡片 key（返回总览时找回那张卡）
let backEl: HTMLElement | null = null
let clicked = false                     // 这次导航是点卡片发起的（被打断、没配上对时，焦点照样给新页 h1）
let animTimer = 0
const root = () => document.documentElement
const inView = (el: HTMLElement) => { const r = el.getBoundingClientRect(); return r.top >= 0 && r.bottom <= window.innerHeight }
const off = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches || !('startViewTransition' in document)

export function clearPending() {
  if (pending) pending.el.style.viewTransitionName = ''
  pending = null
}

function clearBack() {
  if (backEl) backEl.style.viewTransitionName = ''
  backEl = null
}

// 卡片转场期间（去和回）给 html 打标记，样式按它把内容区改成「旧页先淡出、新页过半再淡入」
// 整个转场结束后才清掉：转场还在时改掉标记，内容区的动画名会变，浏览器会重新起一遍动画（多闪一次）。
// 新内容区的动画放完后，等到 html 不再处于 :active-view-transition 再清；1.5 秒兜底（转场被跳过、浏览器不发事件时）
function animate() {
  root().dataset.vtCardAnim = ''
  const done = () => { delete root().dataset.vtCardAnim; clearBack(); root().removeEventListener('animationend', onEnd); window.clearTimeout(animTimer) }
  const active = () => { try { return root().matches(':active-view-transition') } catch { return false } }
  const settle = () => (active() ? requestAnimationFrame(settle) : done())
  const onEnd = (e: AnimationEvent) => { if (e.pseudoElement === '::view-transition-new(page)') settle() }
  window.clearTimeout(animTimer)
  root().addEventListener('animationend', onEnd)
  animTimer = window.setTimeout(done, 1500)
}

/** 点卡片时调用：只给这张卡的标题命名。减弱动态效果或浏览器不支持时不命名，走 ZW-2 的普通切换 */
export function markCard(el: HTMLElement | null, key: string, paths: string[]) {
  clearPending()
  clearBack()
  clicked = true
  if (!el || off() || !inView(el)) return      // 卡片不在视口内（如键盘操作时）不命名，标题不从屏幕外飞出去
  el.style.viewTransitionName = 'card-title'
  pending = { el, key, paths }
}

/** AppShell 的 useLayoutEffect 里调用（新页已提交、新快照还没截）。返回 true 表示从卡片进来，焦点要给新页 h1 */
export function commitCard(pathname: string, pop: boolean): boolean {
  clearBack()
  const card = pending && pending.paths.includes(pathname) ? pending.key : null
  clearPending()
  const fromClick = clicked
  clicked = false
  const prev = entered
  entered = null
  delete root().dataset.vtCard
  if (card) {
    root().dataset.vtCard = ''           // 新页 h1 按样式取名 card-title
    entered = card
    animate()
    return true
  }
  if (fromClick) return pathname !== '/overview'
  // 后退回总览：那张卡在视口内才命名，h1 缩回卡片；不在视口内就不命名，h1 跟内容区一起走，不从屏幕外飞进来
  if (pop && prev && pathname === '/overview' && !off()) {
    const el = document.querySelector<HTMLElement>(`[data-card-title="${prev}"]`)
    if (el && inView(el)) {
      el.style.viewTransitionName = 'card-title'
      backEl = el
      animate()
    }
  }
  return false
}

/** 导航回到空闲但没换到卡片的目标页（被打断、分块取不到）：清掉点击时给的名字 */
export function idleCard(pathname: string) {
  if (pending && !pending.paths.includes(pathname)) clearPending()
}
