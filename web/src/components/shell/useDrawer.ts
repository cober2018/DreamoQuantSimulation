// ZW-6：手机（lg 以下）导航抽屉。遮罩和抽屉一起进出（400ms，cubic-bezier(.32,.72,0,1)），
// 向左拖 1:1 跟手、遮罩跟着进度变淡，松手按速度或拖过一半决定收起还是弹回，剩下的距离按比例接着走；
// 打开时焦点到第一个导航项、Tab 在抽屉里循环、Esc 收起并把焦点还给菜单按钮（背后的内容由 AppShell 加 inert）。
// 减弱动态效果：拖动照样 1:1 跟手（用户自己在操作）；松手后直接到位，遮罩 150ms 淡化（ZW-1 的全局规则处理）。
import { useEffect, useRef, useSyncExternalStore, type RefObject } from 'react'

const MQ = '(max-width: 1023px)'
const subscribe = (cb: () => void) => { const m = window.matchMedia(MQ); m.addEventListener('change', cb); return () => m.removeEventListener('change', cb) }
export const useMobile = () => useSyncExternalStore(subscribe, () => window.matchMedia(MQ).matches, () => false)

const DURATION = 400
const FLICK = 0.3          // 松手速度超过 0.3px/ms 向左就收起

interface Opts {
  open: boolean
  setOpen: (v: boolean) => void
  mobile: boolean
  aside: RefObject<HTMLElement | null>
  overlay: RefObject<HTMLDivElement | null>
  menu: RefObject<HTMLButtonElement | null>
}

export function useDrawer({ open, setOpen, mobile, aside, overlay, menu }: Opts) {
  const giveBack = useRef(false)

  // 焦点：打开时到第一个导航项，Tab / Shift+Tab 在抽屉里循环，Esc 收起
  useEffect(() => {
    const el = aside.current
    if (!mobile || !open || !el) return
    el.querySelector<HTMLElement>('nav a')?.focus({ preventScroll: true })
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') { e.preventDefault(); giveBack.current = true; setOpen(false); return }
      if (e.key !== 'Tab') return
      const items = [...el.querySelectorAll<HTMLElement>('a[href], button:not([disabled])')].filter((x) => x.getClientRects().length > 0)
      if (!items.length) return
      const i = items.indexOf(document.activeElement as HTMLElement)
      if (e.shiftKey && i <= 0) { e.preventDefault(); items[items.length - 1].focus() }
      else if (!e.shiftKey && (i < 0 || i === items.length - 1)) { e.preventDefault(); items[0].focus() }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [open, mobile, aside, setOpen])

  useEffect(() => {
    if (open || !giveBack.current) return
    giveBack.current = false
    menu.current?.focus({ preventScroll: true })
  }, [open, menu])

  // 拖动收起：只认横向拖动；竖向超过横向 10px 算滚动导航列表，不动抽屉
  useEffect(() => {
    const el = aside.current
    if (!mobile || !open || !el) return
    let x0 = 0, y0 = 0, dx = 0, id = -1
    let state: 'idle' | 'maybe' | 'drag' = 'idle'
    let samples: [number, number][] = []
    const nodes = () => [el, overlay.current].filter(Boolean) as HTMLElement[]
    const follow = (d: number) => {
      el.style.transition = 'none'
      el.style.transform = `translateX(${d}px)`
      const o = overlay.current
      if (o) { o.style.transition = 'none'; o.style.opacity = String(Math.max(0, 1 + d / el.offsetWidth)) }
    }
    const down = (e: PointerEvent) => {
      if (e.button !== 0) return
      x0 = e.clientX; y0 = e.clientY; dx = 0; id = e.pointerId; state = 'maybe'; samples = [[e.timeStamp, e.clientX]]
    }
    const move = (e: PointerEvent) => {
      if (e.pointerId !== id || state === 'idle') return
      const mx = e.clientX - x0, my = e.clientY - y0
      if (state === 'maybe') {
        if (Math.abs(my) > Math.abs(mx) + 10) { state = 'idle'; return }
        if (Math.abs(mx) < 10) return
        state = 'drag'
        el.setPointerCapture(id)
      }
      dx = Math.min(0, mx)
      follow(dx)
      samples.push([e.timeStamp, e.clientX])
      if (samples.length > 6) samples.shift()
    }
    const up = (e: PointerEvent) => {
      if (e.pointerId !== id) return
      const was = state
      state = 'idle'
      if (was !== 'drag') return
      const [ta, xa] = samples[0], [tb, xb] = samples[samples.length - 1]
      const v = tb > ta ? (xb - xa) / (tb - ta) : 0
      const w = el.offsetWidth
      const shut = v < -FLICK || dx < -w / 2
      const ms = Math.max(150, Math.round(DURATION * (shut ? (w + dx) / w : -dx / w)))
      for (const n of nodes()) { n.style.transition = ''; n.style.transitionDuration = `${ms}ms` }
      el.style.transform = ''
      if (overlay.current) overlay.current.style.opacity = ''
      // 拖过就不算点击：手指下面的导航项不跳转
      const stop = (c: Event) => { c.preventDefault(); c.stopPropagation() }
      el.addEventListener('click', stop, { capture: true, once: true })
      window.setTimeout(() => el.removeEventListener('click', stop, { capture: true }), 0)
      window.setTimeout(() => { for (const n of nodes()) n.style.transitionDuration = '' }, ms + 50)
      if (shut) setOpen(false)
    }
    el.addEventListener('pointerdown', down)
    el.addEventListener('pointermove', move)
    el.addEventListener('pointerup', up)
    el.addEventListener('pointercancel', up)
    return () => {
      el.removeEventListener('pointerdown', down)
      el.removeEventListener('pointermove', move)
      el.removeEventListener('pointerup', up)
      el.removeEventListener('pointercancel', up)
    }
  }, [open, mobile, aside, overlay, setOpen])

  /** 遮罩、关闭按钮收起：焦点还给菜单按钮 */
  return { closeAndReturn: () => { giveBack.current = true; setOpen(false) } }
}
