import { useSyncExternalStore } from 'react'

// ZW-1：脚本里的平滑滚动（scrollTo / scrollIntoView 的 behavior）CSS 管不到，系统开了「减弱动态效果」时直接跳到位置
export const scrollMotion = (): ScrollBehavior =>
  typeof window !== 'undefined' && window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth'

// ZW-4 补充：实时跟随系统「减弱动态效果」（motion 的 useReducedMotion 只在挂载时读一次，页面开着时改设置不跟）
const RM = '(prefers-reduced-motion: reduce)'
const subscribeRM = (cb: () => void) => { const m = window.matchMedia(RM); m.addEventListener('change', cb); return () => m.removeEventListener('change', cb) }
export const useReducedMotionLive = () => useSyncExternalStore(subscribeRM, () => window.matchMedia(RM).matches, () => false)
