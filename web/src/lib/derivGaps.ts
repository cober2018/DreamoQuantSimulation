// 股指衍生品「本来就没有」的项（ZS-161 第 4 点，总控 12-06）：按网关给的 missing_code 判断，不在前端写死品种。
// 网关把中台代码按类型归一（backend modules.derivative_missing_code）：no_etf_option = 没有对应的 ETF 期权，认沽认购比为空；
// no_index_futures = 没有对应的股指期货，基差、持仓比、成交持仓比为空。missing_reason 是给人看的中文句子，不拿来判断。
// 这些格子显示「—」，不显示「数据待更新」，也不补 0；哪天品种挂牌了，有了数值就显示数值。
// 没有 missing_code、或是认不出的代码，当作暂时缺（「数据待更新」）。
const OPTION_FIELDS = ['pcr_value', 'pcr_zscore_60d']
const FUTURES_FIELDS = ['basis_value', 'basis_zscore_60d', 'position_ratio', 'oi_volume_crowding_zscore_60d', 'oi_volume_ratio_zscore_60d']

export interface NotProvided { fields: string[]; text: string }

export function notProvided(code: unknown): NotProvided | null {
  if (code === 'no_etf_option') return { fields: OPTION_FIELDS, text: '没有对应的 ETF 期权，认沽认购比不显示' }
  if (code === 'no_index_futures') return { fields: FUTURES_FIELDS, text: '没有对应的股指期货，基差、持仓比和成交持仓比不显示' }
  return null
}

/** 这一行的这个字段是不是「本来就没有」：值为空，且 missing_code 说明这个品种没有这一项 */
export function isAbsent(row: { missing_code?: unknown } | null | undefined, field: string): boolean {
  if (!row || (row as Record<string, unknown>)[field] != null) return false
  return !!notProvided(row.missing_code)?.fields.includes(field)
}
