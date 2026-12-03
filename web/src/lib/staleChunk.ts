// 发版后旧标签页的恢复（ZS-155）：页面分块按需加载，发版换了文件名后，发版前打开的标签页再去取旧分块会失败。
// 失败时整页刷新一次换到新版本（正在跳转的，直接打开要去的那一页，不停在原页）；60 秒内已经刷新过还失败，就不再刷新（避免死循环），抛出 StaleChunkError 交给错误页。
export const RELOAD_KEY = 'dk-stale-chunk-reload'
export const RELOAD_WINDOW_MS = 60_000

export class StaleChunkError extends Error {
  readonly stale = true
  constructor(cause?: unknown) {
    super('页面已更新，请刷新')
    this.cause = cause
  }
}

export interface ChunkEnv {
  storage: Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>
  reload: () => void
  go: (href: string) => void
  now: () => number
}

// 本页已经发起了刷新（比如 vite:preloadError 先触发了）：其他失败就安静等刷新，不闪错误页
let reloading = false

const browserEnv = (): ChunkEnv => ({ storage: window.sessionStorage, reload: () => window.location.reload(), go: (href) => window.location.assign(href), now: () => Date.now() })

/** 刷新一次换新版本；返回 true 表示已经发起刷新。target 是正在跳转去的地址（有就整页打开它，没有就刷新当前页）。
 *  60 秒内刷新过、或记不下记号（无法防死循环）时不刷新。 */
export function recoverStaleChunk(env: ChunkEnv = browserEnv(), target?: string | null): boolean {
  let last = 0
  try { last = Number(env.storage.getItem(RELOAD_KEY)) || 0 } catch { /* 读不到当作没刷新过 */ }
  if (env.now() - last < RELOAD_WINDOW_MS) return false
  try { env.storage.setItem(RELOAD_KEY, String(env.now())) } catch { return false }
  reloading = true
  if (target) env.go(target)
  else env.reload()
  return true
}

/** 包住按需加载：成功就清掉记号；失败先刷新一次，刷新期间不渲染错误；刷新过还失败才抛错。
 *  注意：vite:preloadError 的监听里 preventDefault 以后，vite 会让这次 import「成功」返回 undefined——
 *  这时已经在刷新了，只能等着，绝不能当成功去清记号（否则新页面看不到记号，会一直刷新）。 */
export async function loadChunk<T>(load: () => Promise<T>, env?: ChunkEnv, target?: () => string | null): Promise<T> {
  try {
    const mod = await load()
    if (reloading) return new Promise<T>(() => {})
    if (!mod) throw new TypeError('分块内容为空')
    try { (env ?? browserEnv()).storage.removeItem(RELOAD_KEY) } catch { /* 无所谓 */ }
    return mod
  } catch (e) {
    if (reloading || recoverStaleChunk(env, target?.())) return new Promise<T>(() => {})
    throw new StaleChunkError(e)
  }
}

export const isStaleChunkError = (e: unknown) => !!(e && typeof e === 'object' && (e as { stale?: boolean }).stale)
