// 股指衍生品「本来就没有」的项（ZS-161 第 4 点，总控 12-06）：按中台给的 missing_reason 判断，不在前端写死品种。
// 中台说明：*_etf_option_not_listed = 没有对应的 ETF 期权，认沽认购比为空；*_proxy_* = 没有对应的股指期货，基差、持仓比、成交持仓比为空。
// 这些格子显示「—」，不显示「数据待更新」，也不补 0；哪天品种挂牌了，中台不再给这个代码，页面自动显示数值。
// 原因代码本身不显示给用户；认不出的代码当作暂时缺（「数据待更新」）。
const OPTION_FIELDS = ['pcr_value', 'pcr_zscore_60d']
const FUTURES_FIELDS = ['basis_value', 'basis_zscore_60d', 'position_ratio', 'oi_volume_crowding_zscore_60d', 'oi_volume_ratio_zscore_60d']

export interface NotProvided { fields: string[]; text: string }

export function notProvided(reason: unknown): NotProvided | null {
  const r = String(reason ?? '')
  if (/etf_option_not_listed/i.test(r)) return { fields: OPTION_FIELDS, text: '没有对应的 ETF 期权，认沽认购比不显示' }
  if (/_proxy_/i.test(r)) return { fields: FUTURES_FIELDS, text: '没有对应的股指期货，基差、持仓比和成交持仓比不显示' }
  return null
}

/** 这一行的这个字段是不是「本来就没有」：值为空，且原因代码说明这个品种没有这一项 */
export function isAbsent(row: { missing_reason?: unknown } | null | undefined, field: string): boolean {
  if (!row || (row as Record<string, unknown>)[field] != null) return false
  return !!notProvided(row.missing_reason)?.fields.includes(field)
}
