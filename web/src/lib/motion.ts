// ZW-1：脚本里的平滑滚动（scrollTo / scrollIntoView 的 behavior）CSS 管不到，系统开了「减弱动态效果」时直接跳到位置
export const scrollMotion = (): ScrollBehavior =>
  typeof window !== 'undefined' && window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth'
