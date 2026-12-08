// 复盘工作台（ZS-172）的数据块清单：块 id → 网关接口、所需权限、可以写进提示词的字段。
// 这里是纯数据，不引用任何页面模块，检查脚本直接用 node 读它。
// 字段名一律按网关返回的写法（行业表是 sector_code / sector_name / turnover_rate，不是事实视图的 industry_*）。
// 个股名单（stock_code、stock_name、stocks）不进任何块：复盘工作台只用家数、梯队和整体数据。

export type Source =
  | { kind: 'module'; path: string; params?: Record<string, string> }   // 登录后的 /api/v1/<path>
  | { kind: 'supplement'; name: string }                                // 登录后的 /api/v1/supplement/<name>
  | { kind: 'public'; dataset: string }                                 // 免登录的 /api/v1/public/mp/<dataset>（只有最新一天，每个 IP 每分钟 60 次）

export interface BlockDef {
  id: string
  name: string
  /** 需要的权限点；null = 免登录公开接口，人人可取 */
  perms: string[] | null
  sources: Source[]
  fields: string[]
  /** 写进提示词时每张表最多几行（行业、概念这类长表） */
  maxRows?: number
}

export const BLOCKS: BlockDef[] = [
  { id: 'market_overview', name: '市场总览', perms: ['page.overview'],
    sources: [{ kind: 'module', path: 'overview' }, { kind: 'supplement', name: 'index_overview' }],
    fields: ['date', 'index_code', 'index_name', 'close', 'return_1d_pct', 'return_20d_pct', 'index_change_pct',
      'up_count', 'down_count', 'turnover_yi', 'up_turnover_share'] },
  { id: 'index_history', name: '主要指数近 60 日收盘', perms: ['page.overview'],
    sources: [{ kind: 'supplement', name: 'index_history' }], fields: ['date', 'index_code', 'close'], maxRows: 120 },
  { id: 'breadth_history', name: '涨跌家数与成交额近 60 日', perms: ['page.overview'],
    sources: [{ kind: 'supplement', name: 'breadth_history' }],
    fields: ['trade_date', 'up_count', 'down_count', 'turnover_yi', 'up_turnover_share'], maxRows: 60 },
  { id: 'limit_pool', name: '涨停、炸板、跌停近 60 日', perms: ['page.overview'],
    sources: [{ kind: 'supplement', name: 'limit_history' }],
    fields: ['trade_date', 'tier_counts', 'broken_board_count', 'limit_down_count'], maxRows: 60 },
  { id: 'participation', name: '参与度与资金环境', perms: ['page.participation'],
    sources: [{ kind: 'module', path: 'participation' }],
    fields: ['total_amount_yi', 'amount_ratio_20d', 'participation_pctile_60d', 'participation_pctile_250d',
      'low_participation_streak', 'active_sell_ratio', 'sell_pressure_change_1d', 'sell_pressure_change_3d',
      'erp_value_pct', 'yield_10y', 'erp_percentile_252d', 'erp_percentile_3y', 'erp_percentile_5y',
      'current_pe_median', 'break_ratio_pct', 'discount_pct',
      'seal_rate', 'consecutive_board_count', 'max_consecutive_days', 'broken_repair_rate',
      'instrument', 'basis_zscore_60d', 'position_ratio', 'pcr_value', 'pcr_zscore_60d'] },
  { id: 'participation_history', name: '参与度近 60 日', perms: ['page.participation'],
    sources: [{ kind: 'supplement', name: 'participation_history' }],
    fields: ['date', 'turnover', 'recent_position_pct', 'selling_pressure_pct', 'sell_pressure_change_1d', 'sell_pressure_change_3d'],
    maxRows: 60 },
  { id: 'compensation_history', name: '股债收益差近 60 日', perms: ['page.participation'],
    sources: [{ kind: 'supplement', name: 'compensation_history' }], fields: ['date', 'compensation_pct'], maxRows: 60 },
  { id: 'style_history', name: '风格相对强度', perms: ['page.participation'],
    sources: [{ kind: 'supplement', name: 'style_history' }], fields: ['key', 'name', 'strength', 'z_score'] },
  { id: 'industries', name: '行业比较', perms: ['page.industries'],
    sources: [{ kind: 'module', path: 'industries', params: { idx_type: '行业板块' } }],
    fields: ['sector_name', 'sector_return', 'sector_return_5d', 'sector_return_20d', 'sector_return_60d', 'amount',
      'turnover_rate', 'up_stock_ratio', 'above_ma20_ratio', 'rs_ratio', 'rs_momentum', 'net_flow_1d', 'net_flow_5d'],
    maxRows: 40 },
  { id: 'industry_series', name: '单个板块近期序列', perms: ['page.industries', 'data.detail'],
    sources: [], fields: ['trade_date', 'sector_return', 'net_flow_1d', 'amount', 'rs_ratio', 'rs_momentum'] },
  { id: 'themes', name: '题材与涨跌停结构', perms: ['page.themes'],
    sources: [{ kind: 'module', path: 'themes' }],
    fields: ['theme', 'up_count', 'broken_count', 'highest_tier', 'avg_pct', 'tier', 'count'], maxRows: 30 },
  { id: 'seal_time', name: '封板时间分布', perms: ['page.themes', 'data.detail'],
    sources: [{ kind: 'module', path: 'themes' }], fields: ['bucket', 'count'], maxRows: 20 },
  { id: 'open5', name: '开盘五分钟', perms: ['page.history'],
    sources: [{ kind: 'supplement', name: 'open5_history' }],
    fields: ['trade_date', 'coverage_ratio', 'positive_open5_ratio', 'continuation_ratio', 'over_response_ratio'], maxRows: 60 },
  { id: 'calendar', name: '事件日历', perms: ['page.calendar'],
    sources: [{ kind: 'module', path: 'calendar', params: { days: '14' } }],
    fields: ['event_date', 'country', 'title', 'publication_status', 'previous_value', 'consensus_value', 'actual_value'],
    maxRows: 40 },
  { id: 'global_markets', name: '外围市场', perms: null,
    sources: [{ kind: 'public', dataset: 'global_index' }, { kind: 'public', dataset: 'us_sector_etf' },
      { kind: 'public', dataset: 'commodity_fx' }],
    fields: ['date', 'code', 'name', 'market', 'close', 'unit', 'change_pct', 'change_20d_pct'], maxRows: 40 },
  { id: 'macro', name: '中美宏观', perms: null,
    sources: [{ kind: 'public', dataset: 'cn_macro' }, { kind: 'public', dataset: 'us_macro' }],
    fields: ['date', 'period', 'code', 'name', 'value', 'prev', 'unit'], maxRows: 20 },
]

export const blockById = (id: string) => BLOCKS.find((b) => b.id === id)

/** 一次生成要发几次请求：同一个接口只算一次 */
export function requestCount(ids: string[]): { gateway: number; public: number } {
  const keys = new Set<string>()
  for (const id of ids) for (const s of blockById(id)?.sources ?? []) keys.add(JSON.stringify(s))
  const all = [...keys].map((k) => JSON.parse(k) as Source)
  return { gateway: all.filter((s) => s.kind !== 'public').length, public: all.filter((s) => s.kind === 'public').length }
}
