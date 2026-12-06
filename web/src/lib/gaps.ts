// 缺数的显示（12-03）：缺数留空，不补 0。网关给整天缺的交易日补一行 missing=true；单个值缺时是 null。
// 数字显示「—」，移上去写「当日数据暂缺」，图下注明缺哪几天；所选日期整天没有数据时写「该日暂无数据」。
export const DAY_GAP = '当日数据暂缺'
export const NO_DATA = '该日暂无数据'

export interface GapRow { trade_date: string; missing?: boolean }

/** 图下的说明：缺 11-11 的数据；超过 3 天写「缺 N 天的数据（前 3 天 等）」；没有缺口返回空串 */
export function gapNote(rows: GapRow[]): string {
  const days = rows.filter((r) => r.missing).map((r) => r.trade_date.slice(5))
  if (!days.length) return ''
  return days.length <= 3 ? `缺 ${days.join('、')} 的数据。` : `缺 ${days.length} 天的数据（${days.slice(0, 3).join('、')} 等）。`
}

/** 一条曲线里连续缺数的区间：dates 与 values 等长，值为空的相邻日子合成一段 [首日, 末日] */
export function nullStretches(dates: (string | null | undefined)[], values: (unknown | null | undefined)[]): [string, string][] {
  const out: [string, string][] = []
  let start: string | null = null
  let last = ''
  values.forEach((v, i) => {
    const d = dates[i]
    if (v == null && d) { if (start == null) start = d; last = d } else if (start != null) { out.push([start, last]); start = null }
  })
  if (start != null) out.push([start, last])
  return out
}

/** 曲线缺数的图下说明：「无数据：09-08 至 09-18（数据源缺数，不补值）。」超过 3 段只列前 3 段；没有缺数返回空串 */
export function stretchNote(stretches: [string, string][]): string {
  if (!stretches.length) return ''
  const text = ([a, b]: [string, string]) => (a === b ? a.slice(5) : `${a.slice(5)} 至 ${b.slice(5)}`)
  const head = stretches.length <= 3 ? stretches.map(text).join('、') : `${stretches.slice(0, 3).map(text).join('、')} 等 ${stretches.length} 段`
  return `无数据：${head}（数据源缺数，不补值）。`
}
