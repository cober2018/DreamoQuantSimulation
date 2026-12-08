// 复盘工作台（ZS-172）的数据块清单：块 id → 网关接口、所需权限、可以写进提示词的字段。
// 这里是纯数据，不引用任何页面模块，检查脚本直接用 node 读它。
// 字段名一律按网关返回的写法（行业表是 sector_code / sector_name / turnover_rate，不是事实视图的 industry_*）。
// 每块的字段和方法论包 v1（ZS-171，c3 按网关代码推出、我们核对过）的 data_blocks 一致：包里写的是带路径的键
// （participation.participation_observation.trade_date），这里只记最后一段，取数时按键名在这个接口的返回里找。
// v1.1（12-09）按 ZS-173 契约：R8 行业层级、R10 指数位置（index_overview）、R11 外围和宏观登录接口、二档 R1–R5 字段。
// 二档字段中台发布前网关返回空，提示词里写「—」，方法论包有对应的缺数据写法。
// 个股名单（stock_code、stock_name、stocks）不进任何块：复盘工作台只用家数、梯队和整体数据。

export type Source =
  | { kind: 'module'; path: string; params?: Record<string, string> }   // 登录后的 /api/v1/<path>
  | { kind: 'supplement'; name: string }                                // 登录后的 /api/v1/supplement/<name>
  | { kind: 'public'; dataset: string }                                 // 免登录的 /api/v1/public/mp/<dataset>（只有最新一天，每个 IP 每分钟 60 次）
  // 按等级选来源（ZS-173 R11）：有 perm 的账号走 login（登录后的 /api/v1/markets/<dataset>，带历史），没有的走 free（可以没有）
  | { kind: 'tiered'; perm: string; login: Source; free?: Source }

// 外围和宏观：VIP 起走登录接口（和网关 mp_datasets.MARKETS_PERM 一致），免费档照旧用公开接口
const MARKETS_PERM = 'page.participation'
const market = (dataset: string, free: string | null = dataset): Source =>
  ({ kind: 'tiered', perm: MARKETS_PERM, login: { kind: 'module', path: `markets/${dataset}` }, ...(free ? { free: { kind: 'public', dataset: free } } : {}) })

/** 按当前账号把 tiered 来源换成实际要请求的那一个；没有可用来源时返回 null */
export function resolveSource(s: Source, can: (perm: string) => boolean): Source | null {
  return s.kind === 'tiered' ? (can(s.perm) ? s.login : s.free ?? null) : s
}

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
    sources: [{ kind: 'module', path: 'overview' }],
    fields: ['index_code', 'index_change_pct', 'up_count', 'down_count', 'up_ratio', 'turnover_yi'] },
  { id: 'index_overview', name: '主要指数位置', perms: ['page.overview'],
    // 估值两项（valuation、valuation_position_5y_pct）网关只给 VIP 起，免费档返回里没有这两列
    sources: [{ kind: 'supplement', name: 'index_overview' }],
    fields: ['date', 'index_code', 'index_name', 'close', 'return_1d_pct', 'return_20d_pct', 'drawdown_pct', 'valuation', 'valuation_position_5y_pct'] },
  { id: 'index_history', name: '主要指数近 60 日', perms: ['page.overview'],
    sources: [{ kind: 'supplement', name: 'index_history' }],
    fields: ['date', 'index_code', 'close', 'valuation'], maxRows: 120 },
  { id: 'breadth_history', name: '涨跌家数与成交额近 60 日', perms: ['page.overview'],
    sources: [{ kind: 'supplement', name: 'breadth_history' }],
    fields: ['trade_date', 'index_code', 'index_change_pct', 'up_count', 'down_count', 'turnover_yi', 'up_turnover_share', 'data_status', 'up_ratio'], maxRows: 60 },
  { id: 'limit_pool', name: '涨停、炸板、跌停', perms: ['page.overview'],
    sources: [{ kind: 'supplement', name: 'limit_history' }, { kind: 'supplement', name: 'pool_counts' }],
    fields: ['trade_date', 'limit_up_count', 'broken_board_count', 'limit_down_count', 'broken_board_rate', 'pool', 'window_days', 'count', 'status', 'latest_date', 'lag_days'], maxRows: 60 },
  { id: 'participation', name: '参与度与资金环境', perms: ['page.participation'],
    sources: [{ kind: 'module', path: 'participation' }],
    fields: ['trade_date', 'source_trade_date', 'total_amount_billion', 'count_stocks', 'amount_ratio_20d', 'participation_pctile_60d', 'participation_pctile_250d', 'low_participation_streak', 'active_sell_ratio', 'sell_pressure_change_1d', 'sell_pressure_change_3d', 'order_imbalance', 'order_imbalance_delta_1d', 'data_status', 'earnings_yield', 'erp_value_pct', 'yield_10y', 'erp_change_5d_pct', 'erp_change_20d_pct', 'erp_percentile_252d', 'erp_percentile_3y', 'erp_percentile_5y', 'current_pe_median', 'hist_90d_pe_median', 'break_ratio_pct', 'discount_pct', 'seal_rate', 'consecutive_board_count', 'max_consecutive_days', 'first_board_premium', 'broken_repair_rate', 'instrument', 'basis_value', 'basis_zscore_60d', 'position_ratio', 'pcr_value', 'pcr_zscore_60d', 'basis_source_date', 'pcr_source_date', 'missing_reason', 'label', 'net_breadth_pct', 'pos_share', 'neg_share', 'index_name', 'strength_score', 'z_score', 'strength_series', 'source_date', 'value', 'threshold', 'condition_label'] },
  { id: 'participation_history', name: '参与度近 60 日', perms: ['page.participation'],
    sources: [{ kind: 'supplement', name: 'participation_history' }],
    fields: ['date', 'turnover', 'relative_turnover', 'recent_position_pct', 'low_participation_days', 'selling_pressure_pct', 'selling_share_reference_pct', 'sell_pressure_change_1d', 'sell_pressure_change_3d'], maxRows: 60 },
  { id: 'compensation_history', name: '股债收益差近 60 日', perms: ['page.participation'],
    sources: [{ kind: 'supplement', name: 'compensation_history' }],
    fields: ['date', 'compensation_pct'], maxRows: 60 },
  { id: 'style_history', name: '风格相对强度', perms: ['page.participation'],
    sources: [{ kind: 'supplement', name: 'style_history' }],
    fields: ['name', 'strength', 'z_score', 'strength_series'] },
  { id: 'industries', name: '行业比较', perms: ['page.industries'],
    sources: [{ kind: 'module', path: 'industries', params: { idx_type: '行业板块' } }],
    fields: ['sector_code', 'sector_name', 'idx_type', 'sector_return', 'sector_return_5d', 'sector_return_20d', 'sector_return_60d', 'amount', 'turnover_rate', 'up_num', 'down_num', 'member_count', 'up_stock_ratio', 'above_ma20_ratio', 'new_high_20d_ratio', 'di', 'market_amount_share', 'amount_ratio_ma20', 'rs_ratio', 'rs_momentum', 'net_flow_1d', 'net_flow_5d', 'net_flow_20d', 'coverage_ratio', 'is_fallback', 'level', 'di_change_5d', 'strong_member_count', 'trading_heat_pctile_60d', 'trading_heat_level', 'trading_heat_warming_up', 'rotation_quadrant', 'rotation_strength_score', 'rotation_momentum_score', 'top_member_drop_state'], maxRows: 30 },
  { id: 'industry_series', name: '单个板块近期序列', perms: ['page.industries', 'data.detail'],
    sources: [],
    fields: ['trade_date', 'sector_return', 'net_flow_1d', 'amount', 'rs_ratio', 'rs_momentum', 'di', 'di_change_5d', 'rotation_quadrant', 'rotation_strength_score', 'rotation_momentum_score'] },
  { id: 'themes', name: '题材与涨跌停结构', perms: ['page.themes'],
    sources: [{ kind: 'module', path: 'themes' }],
    fields: ['industry', 'up_count', 'broken_count', 'highest_tier', 'avg_return_pct', 'tier', 'count', 'limit_up_count', 'broken_board_count', 'limit_down_count', 'broken_board_rate', 'limit_up_down_ratio', 'trade_date', 'max_ladder'], maxRows: 30 },
  { id: 'seal_time', name: '封板时间分布', perms: ['page.themes', 'data.detail'],
    sources: [{ kind: 'module', path: 'themes' }],
    fields: ['industry', 'seal_time_buckets'], maxRows: 30 },
  { id: 'open5', name: '开盘五分钟与板块统计', perms: ['page.history'],
    sources: [{ kind: 'module', path: 'history' }, { kind: 'supplement', name: 'open5_history' }],
    fields: ['trade_date', 'expected_stock_count', 'open5_ready_count', 'close_ready_count', 'open5_incomplete_count', 'open5_unavailable_count', 'coverage_ratio', 'positive_open5_ratio', 'continuation_ratio', 'over_response_ratio', 'data_status', 'rising_sector_ratio', 'di_mean', 'above_ma20_ratio_median', 'top10_amount_concentration', 'flow_price_divergence_ratio'], maxRows: 60 },
  { id: 'calendar', name: '事件日历', perms: ['page.calendar'],
    sources: [{ kind: 'module', path: 'calendar', params: { days: '14' } }],
    fields: ['event_date', 'event_time', 'country', 'event_type_label', 'title', 'indicator_code', 'period', 'unit', 'publication_status', 'previous_value', 'actual_value', 'consensus_value', 'consensus_source', 'source_importance', 'stock_count', 'holder_count', 'total_float_shares', 'total_float_value_ref', 'ref_close_date', 'publication_status_label'], maxRows: 40 },
  { id: 'global_markets', name: '外围市场', perms: null,
    sources: [market('global_index'), market('global_trend'), market('us_sector_etf'), market('us_theme_etf'), market('commodity_fx')],
    fields: ['code', 'name', 'market', 'date', 'close', 'change_pct', 'change_20d_pct', 'unit'], maxRows: 200 },   // global_trend 是各指数近 20 日收盘，要整段给
  { id: 'macro', name: '中美宏观', perms: null,
    // 免费档的公开 us_macro 里混着美债和联储利率三行（没有近 20 日变化）；VIP 起利率在 macro_markets 里，带近 20 日变化
    sources: [market('cn_macro'), market('us_macro'), market('macro_markets', null)],
    fields: ['code', 'name', 'period', 'value', 'prev', 'unit', 'date', 'change_20d_pct'], maxRows: 30 },
]

export const blockById = (id: string) => BLOCKS.find((b) => b.id === id)

/** 一次生成要发几次请求：同一个接口只算一次；外围和宏观按账号等级算登录接口还是公开接口 */
export function requestCount(ids: string[], can: (perm: string) => boolean): { gateway: number; public: number } {
  const keys = new Set<string>()
  for (const id of ids) for (const s of blockById(id)?.sources ?? []) { const r = resolveSource(s, can); if (r) keys.add(JSON.stringify(r)) }
  const all = [...keys].map((k) => JSON.parse(k) as Source)
  return { gateway: all.filter((s) => s.kind !== 'public').length, public: all.filter((s) => s.kind === 'public').length }
}
