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
