// 复盘工作台（ZS-172）：在浏览器里取当天快照。用户点一次「取今日数据」才发请求，不轮询；
// 同一个接口只请求一次。没有权限的块不请求，直接写「无此数据（需要更高等级）」。
import { getModule } from '@/lib/api'
import { blockById, resolveSource, type Source } from './blocks'
import type { BlockSnap } from './prompt'
import { toTable } from './table'

const keyOf = (s: Source) => JSON.stringify(s)

async function fetchSource(s: Source): Promise<unknown | null> {
  if (s.kind === 'module') {
    const r = await getModule(s.path, s.params ?? {})
    return r && !['unauthorized', 'forbidden', 'rate_limited', 'upstream_error', 'server_error'].includes(String(r.status)) ? r : null
  }
  if (s.kind === 'supplement') {
    const r = await getModule(`supplement/${s.name}`)
    return r && r.status === 'ok' ? r : null
  }
  if (s.kind !== 'public') return null   // tiered 在 takeSnapshot 里已经换成实际来源，不会到这里
  // 免登录公开接口（缺口 1 方案 A）：不带登录信息
  try {
    const resp = await fetch(`/api/v1/public/mp/${s.dataset}`, { credentials: 'omit' })
    return resp.ok ? await resp.json() : null
  } catch { return null }
}

export async function takeSnapshot(blockIds: string[], can: (perm: string) => boolean, lockText: (perm: string) => string):
  Promise<Record<string, BlockSnap>> {
  const out: Record<string, BlockSnap> = {}
  const wanted = new Map<string, Source>()
  for (const id of blockIds) {
    const b = blockById(id)
    if (!b) continue
    const missing = (b.perms ?? []).find((p) => !can(p))
    if (missing) { out[id] = { name: b.name, status: 'locked', reason: lockText(missing) }; continue }
    const srcs = b.sources.map((s) => resolveSource(s, can)).filter((s): s is Source => !!s)
    if (!srcs.length) { out[id] = { name: b.name, status: 'skipped', reason: '这一版暂不提供' }; continue }
    srcs.forEach((s) => wanted.set(keyOf(s), s))
  }
  const got = new Map<string, unknown | null>()
  await Promise.all([...wanted].map(async ([k, s]) => { got.set(k, await fetchSource(s)) }))

  for (const id of blockIds) {
    const b = blockById(id)
    if (!b || out[id]) continue
    const bodies = b.sources.map((s) => resolveSource(s, can)).filter((s): s is Source => !!s).map((s) => got.get(keyOf(s)))
    if (bodies.every((x) => x == null)) { out[id] = { name: b.name, status: 'error', reason: '数据暂时取不到' }; continue }
    const parts = bodies.filter((x) => x != null).map((x) => toTable(x, b.fields, b.maxRows))
    const hit = parts.filter((p) => p.rows > 0)
    if (!hit.length) { out[id] = { name: b.name, status: 'missing', reason: '当天没有数据' }; continue }
    const dates = hit.map((p) => p.date).filter((d): d is string => !!d).sort()
    out[id] = { name: b.name, status: 'ok', date: dates.at(-1) ?? null, text: hit.map((p) => p.text).join('\n\n') }
  }
  return out
}
