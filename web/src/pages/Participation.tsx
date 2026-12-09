import { useMemo, useState, type ReactNode } from 'react'
import { PageFrame } from '@/components/shell/PageFrame'
import { Panel } from '@/components/shell/Panel'
import { DateInput } from '@/components/shell/DateInput'
import { DateTag } from '@/components/shell/DateTag'
import { IndGate, ModuleGate } from '@/components/shell/Gates'
import { BulletBar } from '@/components/charts/BulletBar'
import { DayChip } from '@/components/charts/DayChip'
import { PercentileBand } from '@/components/charts/PercentileBand'
import { SeriesChart } from '@/components/charts/SeriesChart'
import { TrendTile } from '@/components/charts/TrendTile'
import { ZRuler, zText, type RulerRow } from '@/components/charts/ZRuler'
import { BlurFade } from '@/components/fx/blur-fade'
import { HaloSegmented } from '@/components/fx/halo-segmented'
import { useQuery } from '@tanstack/react-query'
import { fmt, getModule, exportQuery } from '@/lib/api'
import { useCan } from '@/lib/auth'
import { useModule, useSupplementQuery } from '@/lib/queries'
import { useOpenText } from '@/stores/moduleAccess'
import { isAbsent, notProvided } from '@/lib/derivGaps'
import { nullStretches, stretchNote } from '@/lib/gaps'

// 上游 *_pct 字段已是百分数；分位为 0–100 的数值，缺失多因历史样本不足
const num = (v: unknown): number | null => {
  if (v == null || v === '') return null
  const n = Number(v)
  return Number.isFinite(n) ? n : null
}
const pctPoint = (v: unknown) => (num(v) == null ? '—' : `${num(v)!.toFixed(2)}%`)
const pp = (v: unknown) => (num(v) == null ? '—' : `${num(v)! > 0 ? '+' : ''}${num(v)!.toFixed(2)} pp`)
// history 视图的卖出占比是百分数（52.3），observation 的 active_sell_ratio 是比例（0.523）；回看时换成比例，和当日值同一格式
const pctToRatio = (v: unknown) => { const n = num(v); return n == null ? null : n / 100 }
const PENDING = '数据待更新'
const pctFmt = { style: 'percent', minimumFractionDigits: 1, maximumFractionDigits: 1 } as const

const INST_LABEL: Record<string, string> = { HS300: '沪深300', CSI500: '中证500', SSE50: '上证50', CSI1000: '中证1000', STAR50: '科创50' }
// 近 60 日标准分历史（注意：成交持仓比在历史视图里的键名与当日视图不同）
const DH_METRICS = [
  { value: 'basis_zscore_60d', label: '基差标准分' },
  { value: 'pcr_zscore_60d', label: '认沽认购比标准分' },
  { value: 'oi_volume_ratio_zscore_60d', label: '成交持仓比标准分' },
]
const DH_INSTRUMENTS = ['HS300', 'SSE50', 'CSI500', 'CSI1000', 'STAR50']
// 历史视图与当日视图里同一指标的键名对应；要点行用的短名
const TODAY_KEY: Record<string, string> = { basis_zscore_60d: 'basis_zscore_60d', pcr_zscore_60d: 'pcr_zscore_60d', oi_volume_ratio_zscore_60d: 'oi_volume_crowding_zscore_60d' }
const METRIC_SHORT: Record<string, string> = { basis_zscore_60d: '基差', pcr_zscore_60d: '认沽认购比', oi_volume_ratio_zscore_60d: '成交持仓比' }
// 多条线用 series-1～5（五个色相分得开，不用红绿，红绿留给涨跌）；颜色跟着品种走，不跟排位走
const SERIES_COLORS = ['var(--c-series-1)', 'var(--c-series-2)', 'var(--c-series-3)', 'var(--c-series-4)', 'var(--c-series-5)']
const dhColor = (ins: string) => SERIES_COLORS[Math.max(0, DH_INSTRUMENTS.indexOf(ins)) % SERIES_COLORS.length]
const STYLE_COLORS = SERIES_COLORS.slice(0, 4)

// 开盘五分钟（原历史复盘页的一块，2026-11 搬到本页）
const OPEN5 = [
  { key: 'coverage_ratio', label: '覆盖率', color: 'var(--c-series-4)', sub: (r: any) => `${fmt.num(r.open5_ready_count, 0)} / ${fmt.num(r.expected_stock_count, 0)} 只` },
  { key: 'positive_open5_ratio', label: '09:35 高于前收的个股占比', color: 'var(--c-series-1)', sub: (r: any) => `共 ${fmt.num(r.open5_ready_count, 0)} 只` },
  { key: 'continuation_ratio', label: '延续占比（两段都不跌）', color: 'var(--c-series-3)', sub: (r: any) => `共 ${fmt.num(r.close_ready_count, 0)} 只` },
  { key: 'over_response_ratio', label: '过度反应占比（先不跌后跌）', color: 'var(--c-series-2)', sub: (r: any) => `共 ${fmt.num(r.close_ready_count, 0)} 只` },
] as const
// 近 n 个点的均值；窗口里有效值不足 3 个时不给，不拿更少的点凑
const movingMean = (vals: (number | null)[], n: number) => vals.map((_, i) => {
  const w = vals.slice(Math.max(0, i - n + 1), i + 1).filter((v): v is number => v != null)
  return i >= n - 1 && w.length >= 3 ? +(w.reduce((a, b) => a + b, 0) / w.length).toFixed(1) : null
})
// 纵轴范围：按数值本身的高低定上下限并留一点边，再取整到好看的刻度（1 / 2 / 5 × 10ⁿ）。波动小的序列从 0 起画会压成一条直线
// 比较时留一点容差：0.2 ÷ 0.1 在浮点里略大于 2，不留容差会跳到 0.5 这一档
const niceStep = (x: number) => { const m = 10 ** Math.floor(Math.log10(x)); const n = x / m; return (n <= 1.000000001 ? 1 : n <= 2.000000001 ? 2 : n <= 5.000000001 ? 5 : 10) * m }
const niceDomain = (vals: number[]): { domain: [number, number]; decimals: number } | null => {
  if (vals.length < 2) return null
  const lo = Math.min(...vals), hi = Math.max(...vals)
  const span = hi - lo || Math.max(Math.abs(hi) * 0.1, 0.1)
  const step = niceStep(span / 4)
  const fix = (v: number) => +v.toFixed(10)
  return { domain: [fix(Math.floor((lo - span * 0.05) / step) * step), fix(Math.ceil((hi + span * 0.05) / step) * step)],
    decimals: Math.max(0, -Math.floor(Math.log10(step))) }
}

const Note = ({ children }: { children: ReactNode }) => <p className="mt-3 text-[11px] leading-relaxed text-ink-3">{children}</p>
const Muted = ({ children }: { children: ReactNode }) => <p className="text-sm text-ink-3">{children}</p>
const th = 'px-2 py-2 text-right font-normal'
const td = 'tnum px-2 py-2 text-right'

export function Component() {
  const openText = useOpenText()
  const can = useCan()
  const [tradeDate, setTradeDate] = useState('')
  const [dhMetric, setDhMetric] = useState(DH_METRICS[0].value)
  const [dhHover, setDhHover] = useState<number | null>(null)
  const [dhFocus, setDhFocus] = useState<string | null>(null)
  const [styleHover, setStyleHover] = useState<number | null>(null)
  // 指针停在图例或线末名字上时临时突出那条线（不改点选的聚焦）
  const [dhHot, setDhHot] = useState<string | null>(null)
  const dhLit = dhHot ?? dhFocus
  const [styleHot, setStyleHot] = useState<string | null>(null)
  const [o5Hover, setO5Hover] = useState<number | null>(null)
  // 参与热度、卖压两个面板各自共用回看（12-06 用户报：参与热度不能交互、看不到历史；卖压缓和程度、近 3 日卖压趋势没有历史）
  const [heatHover, setHeatHover] = useState<number | null>(null)
  const [spHover, setSpHover] = useState<number | null>(null)
  const { env, loading, load } = useModule('participation', { trade_date: tradeDate || undefined })
  const ready = !!env.trade_date
  const partHist = (useSupplementQuery('participation_history', env.trade_date, ready).data?.rows || []) as any[]
  const compHist = (useSupplementQuery('compensation_history', env.trade_date, ready).data?.rows || []) as any[]
  // 开盘五分钟沿用原接口和原权限点；用 getModule 而非 useModule：后者会覆盖本页的模块权限状态
  const canOpen5 = can('page.history')
  const open5 = useQuery({ queryKey: ['open5', env.trade_date], enabled: ready && canOpen5, queryFn: async () => (await getModule('history', { trade_date: env.trade_date }))?.data?.open5 ?? null }).data ?? null
  const open5Hist = ((useSupplementQuery('open5_history', env.trade_date, ready && canOpen5).data?.rows || []) as any[]).slice().sort((a, b) => String(a.trade_date).localeCompare(String(b.trade_date)))
  const o5Row = o5Hover == null ? open5 : open5Hist[o5Hover] ?? open5
  // 回看时说明跟着悬停的那天走（12-07 用户看 11-10 时卡片是 4,674 只，下面的说明还是 12-04 的 5,069 只，自相矛盾）。
  // 10-14..10-27 已在 12-07 的 09-21 区间重算后回到 99.2%–99.4%；10-28..11-10 的 ~89% 有两个成因：
  // ① 10-13 分钟底表真丢（约 3/4，424 只里 418 只真丢；中台已定问财补源路径，待配额重置执行）；
  // ② 新股上市不足 20 日等天然属性（约 1/4，无可补分钟，属口径问题，中台另有口径提案）。
  // 另注意：10-14..10-27 是区间重算写的（基准历史累积、更容易凑满），10-28..11-10 是每日任务写的（只看前 20 个交易日），
  // 两段口径不同（中台口径提案 propose-open5-baseline-caliber-options-v1）
  const o5Partial = o5Row?.coverage_ratio != null && o5Row.coverage_ratio < 1
  // 覆盖不全时写明差在哪：中台把每只股票分成计入（开盘头 5 分钟分钟线齐全、且前 20 个交易日都有有效的开盘成交额）、
  // 不完整、没有分钟线三种，只有计入的算进分子。「不完整」有两种：不足 5 根，或 5 根齐全但 20 日量能基准不够
  // （12-06 中台核对 12-04：151 只不完整的都属于后一种，不是漏采）。应覆盖数减去有开盘分钟记录的数，是当天没有记录的股票数。
  // 分母是沪深上市股票，不含北交所（用户 12-06 在中台会话里定的；分钟线采集本来就不采北交所），中台 12-07 已按新口径重写完历史
  const o5Uncovered = (() => {
    const expected = num(o5Row?.expected_stock_count), observed = num(o5Row?.open5_observed_count)
    const none = expected != null && observed != null ? expected - observed : null
    const inc = num(o5Row?.open5_incomplete_count), un = num(o5Row?.open5_unavailable_count)
    // 中台把「不完整」按原因拆成两列（add-open5-incomplete-reason-breakdown-v1）。两列都有值才按原因写；
    // 字段缺失或为 null（中台发版、历史回刷之前的日子）照旧写合并的一句。bars 列实测恒为 0（开盘 5 根会被补齐，
    // 当天完全没有分钟线的记在 unavailable），所以不单独写「不足 5 根」，和没有分钟线的合成一句
    const base = num(o5Row?.open5_incomplete_baseline_count), bars = num(o5Row?.open5_incomplete_bars_count)
    if (base != null && bars != null) {
      const short = bars + (un ?? 0)
      return [
        base > 0 ? `20 日量能基准不够的 ${fmt.num(base, 0)} 只` : '',
        short > 0 ? `当天开盘分钟线不足 5 根或没有分钟线的 ${fmt.num(short, 0)} 只` : '',
        none != null && none > 0 ? `没有开盘分钟记录的 ${fmt.num(none, 0)} 只` : '',
      ].filter(Boolean).join('、')
    }
    return [
      inc != null && inc > 0 ? `开盘分钟线不完整的 ${fmt.num(inc, 0)} 只（不足 5 根，或 20 日量能基准不够）` : '',
      un != null && un > 0 ? `当天没有开盘分钟线的 ${fmt.num(un, 0)} 只（多见于新股上市首日、长期停牌）` : '',
      none != null && none > 0 ? `没有开盘分钟记录的 ${fmt.num(none, 0)} 只` : '',
    ].filter(Boolean).join('、')
  })()
  // 卖压相对强度是 20 日分位，单日跳动大；叠一条 5 日均值看趋势
  const pressureRaw = partHist.map((r) => num(r.selling_pressure_pct))
  const pressureMean = movingMean(pressureRaw, 5)
  const pressureData = partHist.map((r, i) => ({ date: r.date, raw: pressureRaw[i], mean: pressureMean[i] }))
  // 走势图里连续缺数的区间写在图下，不让人以为是图坏了。中台 history 视图不返回 data_status=missing 的日子
  // （网关按交易日历补出缺口行，这里显示的是单个值为空的日子）
  const pressureGap = stretchNote(nullStretches(partHist.map((r) => r.date), pressureRaw))
  // 股权风险补偿的纵轴按数值范围缩放；全部相同或只有一个点时不指定范围
  const compAxis = niceDomain(compHist.map((r) => num(r.compensation_pct)).filter((v): v is number => v != null))

  const d = env.data
  const obs = d?.participation_observation || {}
  // 回看某一天时三张卡的值都取那一天的 history 行；最新一日（与 observation 同一天）取 observation 的原值
  const heatRow = heatHover == null ? undefined : partHist[heatHover]
  const heatLatest = heatHover == null || heatRow?.date === obs.trade_date
  const spRow = spHover == null ? undefined : partHist[spHover]
  const spLatest = spHover == null || spRow?.date === obs.trade_date
  const spDate = spHover == null ? obs.trade_date : spRow?.date
  const sellShare = spLatest ? num(obs.active_sell_ratio) : pctToRatio(spRow?.selling_share_reference_pct)
  const spChange1 = spLatest ? num(obs.sell_pressure_change_1d) : num(spRow?.sell_pressure_change_1d)
  const spChange3 = spLatest ? num(obs.sell_pressure_change_3d) : num(spRow?.sell_pressure_change_3d)
  const spSeries1 = partHist.map((r) => num(r.sell_pressure_change_1d))
  const spSeries3 = partHist.map((r) => num(r.sell_pressure_change_3d))
  // 有效点不足 2 个就不画迷你图（网关还没发、或中台这两天没给值时，卡片下方不留一块空白）
  const spark = (s: (number | null)[]) => (s.filter((v) => v != null).length >= 2 ? s : undefined)
  const erp = d?.erp || {}
  const deriv: any[] = d?.derivatives || []
  const val = d?.valuation || {}
  const bc = d?.bottom_conditions || null
  const style = d?.style_strength || null
  const camps: any[] = style?.camps || []
  const dhRows: any[] = d?.derivatives_history || []
  const valHasData = Object.values(val).some((v) => v != null)

  const dhDates = [...new Set(dhRows.map((r) => String(r.trade_date)))].sort()
  const dhCell = (ins: string, dt: string) => dhRows.find((r) => r.instrument === ins && String(r.trade_date) === dt) || null
  const todayRow = (ins: string) => deriv.find((r) => r.instrument === ins) || null
  const rulerIns = DH_INSTRUMENTS.filter((i) => todayRow(i) || dhRows.some((r) => r.instrument === i))
  const todayKey = TODAY_KEY[dhMetric]
  // 当日位置取当日数据；指针移到折线上时，取那一天的历史值
  const rulerRows: RulerRow[] = rulerIns.map((ins) => {
    const hist = dhDates.map((dt) => num(dhCell(ins, dt)?.[dhMetric])).filter((v): v is number => v != null)
    const row = todayRow(ins)
    const value = dhHover == null ? num(row?.[todayKey]) : num(dhCell(ins, dhDates[dhHover])?.[dhMetric])
    return { key: ins, label: INST_LABEL[ins] || ins, value, min: hist.length >= 2 ? Math.min(...hist) : null, max: hist.length >= 2 ? Math.max(...hist) : null, absent: value == null && isAbsent(row, todayKey) }
  })
  // 要点：当日三个指标里 |标准分| ≥ 1 的项，按绝对值从大到小。品种本来就没有的项（按网关 missing_code）不计入待更新、也不计入总数
  const highlights = useMemo(() => {
    const out: { ins: string; metric: string; v: number }[] = []
    let missing = 0, absent = 0
    for (const ins of rulerIns) for (const m of DH_METRICS) {
      if (isAbsent(todayRow(ins), TODAY_KEY[m.value])) { absent++; continue }
      const v = num(todayRow(ins)?.[TODAY_KEY[m.value]])
      if (v == null) missing++
      else if (Math.abs(v) >= 1) out.push({ ins, metric: m.value, v })
    }
    out.sort((x, y) => Math.abs(y.v) - Math.abs(x.v))
    return { items: out, missing, total: rulerIns.length * DH_METRICS.length - absent }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [deriv, dhRows])
  // 品种本来就没有的项，各写一句（按 missing_code；不显示原因文字）；没有代码的不写，那几格照常显示「数据待更新」
  const derivNotes = deriv.map((r) => ({ key: r.instrument, label: INST_LABEL[r.instrument] || r.instrument, gap: notProvided(r.missing_code), row: r }))
    .filter((g) => g.gap && g.gap.fields.some((f) => isAbsent(g.row, f)))  // 有代码但数值都在（如旧的代理数据）时不写这句
  const dhChartData = dhDates.map((dt) => ({ date: dt, ...Object.fromEntries(rulerIns.map((ins) => [ins, num(dhCell(ins, dt)?.[dhMetric])])) }))
  const dhVals = dhChartData.flatMap((r) => rulerIns.map((i) => (r as any)[i] as number | null)).filter((v): v is number => v != null)
  const dhDomain: [number, number] = [Math.min(-3, Math.floor(Math.min(0, ...dhVals))), Math.max(3, Math.ceil(Math.max(0, ...dhVals)))]
  const dhChipDate = dhHover == null ? env.trade_date : dhDates[dhHover]

  const seriesN = Math.max(0, ...camps.map((c) => c.strength_series?.length || 0))
  const campsWithSeries = camps.filter((c) => c.strength_series?.length)
  // 横轴用序列自带的实际日期；旧快照没有日期时退回观测序号
  const styleDates: (string | null)[] | null = campsWithSeries.find((c) => Array.isArray(c.series_dates) && c.series_dates.length === seriesN)?.series_dates ?? null
  const styleX = (i: number) => styleDates?.[i] || `#${i + 1}`
  const styleData = Array.from({ length: seriesN }, (_, i) => ({ n: styleX(i), ...Object.fromEntries(campsWithSeries.map((c) => [c.key, typeof c.strength_series[i] === 'number' ? c.strength_series[i] : null])) }))

  let order = 0
  const delay = () => Math.min(order++ * 0.06, 0.4)

  return (
    <PageFrame exportQuery={exportQuery('participation', { trade_date: tradeDate })} title="参与度与资金环境" question="参与和资金结构相对历史怎样变化？" env={env} loading={loading} onRetry={load} onJump={setTradeDate}
      tools={<DateInput value={tradeDate || env.trade_date || ''} onChange={setTradeDate} />}>
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">

        <ModuleGate module="observation">
          <BlurFade delay={delay()} className="lg:col-span-2">
            {/* 12-04 用户要求：三市成交额只在市场总览看（卡片柱子带 20 日均值），这里不再重复放成交额和它的柱图 */}
            <Panel title={<>参与热度<DateTag date={obs.trade_date} pageDate={env.trade_date} /></>} hint="参与是在升温还是降温，低参与持续了几天"
              action={partHist.length > 1 ? <DayChip hover={heatHover} date={heatHover == null ? obs.trade_date : heatRow?.date} /> : undefined}>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                <IndGate ind="participation.observation.amount_ratio_20d">
                  <TrendTile label="成交额 / 前 20 日中位数" unit="倍" value={heatLatest ? num(obs.amount_ratio_20d) : num(heatRow?.relative_turnover)} format={{ minimumFractionDigits: 2, maximumFractionDigits: 2 }} series={partHist.map((r) => r.relative_turnover)} hover={heatHover} onHover={setHeatHover} />
                </IndGate>
                <IndGate ind="participation.observation.participation_pctile_60d">
                  <TrendTile label="成交额分位（60 日）" value={heatLatest ? num(obs.participation_pctile_60d) : num(heatRow?.recent_position_pct)} format={{ minimumFractionDigits: 1, maximumFractionDigits: 1 }} sub="0–100，不含当日" series={partHist.map((r) => r.recent_position_pct)} hover={heatHover} onHover={setHeatHover} />
                </IndGate>
                <IndGate ind="participation.observation.low_participation_streak">
                  <TrendTile label="低参与连续天数" unit="交易日" value={heatLatest ? num(obs.low_participation_streak) : num(heatRow?.low_participation_days)} format={{ maximumFractionDigits: 0 }} series={partHist.map((r) => r.low_participation_days)} hover={heatHover} onHover={setHeatHover} />
                </IndGate>
              </div>
              {partHist.length > 1 && <p className="mt-3 text-[11px] text-ink-3">移到曲线上可回看近 {partHist.length} 个交易日中的任意一天，三张卡一起回到那一天。</p>}
            </Panel>
          </BlurFade>
        </ModuleGate>

        <ModuleGate module="observation">
          <BlurFade delay={delay()}>
            <Panel title="卖压相对强度" hint="抛售压力在高位还是低位，最近是增强还是缓和" className="h-full"
              action={partHist.length > 1 ? <DayChip hover={spHover} date={spDate} /> : undefined}>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                <IndGate ind="participation.observation.active_sell_ratio">
                  <TrendTile label="主动卖出占比" value={sellShare} format={pctFmt} series={partHist.map((r) => r.selling_share_reference_pct)} hover={spHover} onHover={setSpHover} />
                </IndGate>
                <IndGate ind="participation.observation.sell_pressure_change_1d">
                  <TrendTile label="卖压缓和程度（1 日变化，正值为缓和）" text={spChange1 == null ? '—' : fmt.signed(spChange1, 3)} series={spark(spSeries1)} hover={spHover} onHover={setSpHover} />
                </IndGate>
                <IndGate ind="participation.observation.sell_pressure_change_3d">
                  <TrendTile label="近 3 日卖压趋势（斜率，正值为缓和）" text={spChange3 == null ? '—' : fmt.signed(spChange3, 4)} series={spark(spSeries3)} hover={spHover} onHover={setSpHover} />
                </IndGate>
              </div>
              {partHist.length > 0 && (
                <div className="mt-4">
                  <div className="mb-1 flex flex-wrap items-center justify-between gap-2 text-[11px] text-ink-3">
                    <span>近 {partHist.length} 个交易日 · 数值越高压力越强（0–100，虚线为 30 和 70）</span>
                    <span className="flex items-center gap-4"><span className="flex items-center gap-1.5"><i className="inline-block h-[3px] w-3.5 rounded bg-[var(--c-viz-1)]" />5 日均值</span><span className="flex items-center gap-1.5"><i className="inline-block h-px w-3.5 bg-[var(--c-viz-5)]" />每日值</span></span>
                  </div>
                  <SeriesChart data={pressureData} xKey="date" height={200}
                    series={[{ key: 'raw', label: '每日值', color: 'var(--c-viz-5)', type: 'line', opacity: 0.45, width: 1 }, { key: 'mean', label: '5 日均值', color: 'var(--c-viz-1)', type: 'line', width: 2.6 }]}
                    yDomain={[0, 100]} refLines={[{ y: 30 }, { y: 70 }]} onHover={setSpHover}
                    xTickFormat={(v) => String(v).slice(5)} valueFormat={(v) => v.toFixed(1)} axisFormat={(v) => String(Math.round(v))} />
                  {pressureGap && <p className="mt-2 text-[11px] text-ink-3">{pressureGap}</p>}
                </div>
              )}
              <Note>卖压相对强度 0–100，越高表示卖压相对近期越大，不是卖出占比本身。单日数值跳动大，看趋势用粗线（5 日均值），细线是每日值。{partHist.length > 1 && `移到卡片或曲线上可回看近 ${partHist.length} 个交易日中的任意一天。`}</Note>
            </Panel>
          </BlurFade>
        </ModuleGate>

        <ModuleGate module="erp">
          <BlurFade delay={delay()}>
            <Panel title="股债收益差" hint={<>股票相对债券的收益补偿处在历史什么位置{openText('erp')}</>} className="h-full">
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                <IndGate ind="participation.erp.erp_value_pct">
                  <TrendTile label="股债收益差" text={pctPoint(erp.erp_value_pct)} sub={`盈利收益率 ${fmt.ratio(erp.earnings_yield, 2)} · 10 年期国债 ${pctPoint(erp.yield_10y)}`} />
                </IndGate>
                <IndGate ind="participation.erp.erp_change_5d_pct"><TrendTile label="5 日变化" text={pp(erp.erp_change_5d_pct)} /></IndGate>
                <IndGate ind="participation.erp.erp_change_20d_pct"><TrendTile label="20 日变化" text={pp(erp.erp_change_20d_pct)} /></IndGate>
              </div>
              <div className="mt-4 space-y-2" aria-label="股债收益差历史位置">
                {[['erp_percentile_252d', '近 252 日'], ['erp_percentile_3y', '近 3 年'], ['erp_percentile_5y', '近 5 年']].map(([key, label]) => (
                  <IndGate key={key} ind={`participation.erp.${key}`}><PercentileBand label={label} value={num(erp[key])} /></IndGate>
                ))}
                <p className="text-[11px] text-ink-3">历史位置 0 最低、100 最高，越高表示当前值在历史上越靠上，只描述历史相对水平。</p>
              </div>
              {compHist.length > 0 && (
                <div className="mt-4">
                  <div className="mb-1 text-[11px] text-ink-3">股权风险补偿（逐日）· 单位：%{compAxis && ' · 纵轴按数值范围缩放，不从 0 起画'}</div>
                  <SeriesChart data={compHist} xKey="date" height={170} series={[{ key: 'compensation_pct', label: '股权风险补偿', color: 'var(--c-viz-2)', type: 'line' }]}
                    yDomain={compAxis?.domain} xTickFormat={(v) => String(v).slice(5)} valueFormat={(v) => `${v.toFixed(2)}%`} axisFormat={(v) => v.toFixed(compAxis?.decimals ?? 1)} />
                </div>
              )}
            </Panel>
          </BlurFade>
        </ModuleGate>

        <ModuleGate module="derivatives">
          <BlurFade delay={delay()} className="lg:col-span-2">
            <Panel title="衍生品标准分" hint="今天的数值和它自己近 60 日相比，处在什么位置。0 是近 60 日的平均水平，±1 以内是多数交易日所在的范围。"
              action={dhDates.length > 0 ? <DayChip hover={dhHover} date={dhChipDate} /> : undefined}>
              <div className="mb-3 flex flex-wrap items-center gap-2 text-xs">
                {highlights.items.length > 0 ? highlights.items.map((h) => (
                  <button key={`${h.ins}-${h.metric}`} type="button" onClick={() => { setDhMetric(h.metric); setDhFocus(h.ins) }}
                    className="cursor-pointer rounded-full border px-2.5 py-0.5 hover:bg-surface-hover" style={{ borderColor: h.v > 0 ? 'hsl(28 85% 50% / .6)' : 'hsl(214 70% 48% / .6)' }}>
                    {INST_LABEL[h.ins] || h.ins} · {METRIC_SHORT[h.metric]} <span className="tnum">{zText(h.v)}</span>
                  </button>
                )) : rulerIns.length > 0 && <span className="text-ink-3">当日 {highlights.total - highlights.missing} 项全部在 ±1 以内。</span>}
                {highlights.missing > 0 && <span className="text-ink-3">另有 {highlights.missing} 项{PENDING}。</span>}
              </div>
              <div className="-mx-1 mb-2 flex justify-start overflow-x-auto px-1 py-1">
                <HaloSegmented items={DH_METRICS} value={dhMetric} onValueChange={setDhMetric} translucent={false} className="max-w-full [&_button]:whitespace-nowrap [&_button]:px-3" />
              </div>
              {rulerRows.length > 0 ? (
                <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
                  <div className="min-w-0 lg:col-span-5">
                    <div className="mb-2 text-xs text-ink-3">{dhHover == null ? '当日位置' : `${dhChipDate} 位置`}</div>
                    <ZRuler rows={rulerRows} focus={dhFocus} onFocus={setDhFocus} />
                  </div>
                  <div className="min-w-0 lg:col-span-7">
                    <div className="mb-1 flex flex-wrap items-center justify-between gap-2 text-[11px] text-ink-3">
                      <span>近 {dhDates.length || 60} 个交易日走势</span>
                      <span className="flex flex-wrap gap-x-3 gap-y-1">{rulerIns.map((ins) => <span key={ins} className="flex items-center gap-1.5" onMouseEnter={() => setDhHot(ins)} onMouseLeave={() => setDhHot(null)}><i className="inline-block h-0.5 w-3.5 rounded" style={{ background: dhColor(ins) }} />{INST_LABEL[ins] || ins}</span>)}</span>
                    </div>
                    {dhDates.length > 0 ? (
                      <SeriesChart data={dhChartData} xKey="date" height={260} yDomain={dhDomain} xTickFormat={(d) => String(d).slice(5)} valueFormat={(v) => v.toFixed(2)} axisFormat={(v) => (v > 0 ? `+${v}` : String(v))}
                        bands={[{ y1: -1, y2: 1 }]} refLines={[{ y: -2 }, { y: 0 }, { y: 2 }]} onHover={setDhHover}
                        series={rulerIns.map((ins) => ({ key: ins, label: INST_LABEL[ins] || ins, color: dhColor(ins), type: 'line' as const, opacity: dhLit && dhLit !== ins ? 0.2 : 1, width: dhLit === ins ? 2.8 : 1.5 }))} />
                    ) : <Muted>暂无标准分历史。</Muted>}
                  </div>
                </div>
              ) : <Muted>当日衍生品标准分暂缺（{PENDING}）。</Muted>}
              <Note>暂时缺的值显示「{PENDING}」，品种本来没有的项显示「—」，都不按 0 处理。橙色为偏高，蓝色为偏低，颜色不代表好坏。{derivNotes.map((g) => `${g.label}${g.gap!.text}。`).join('')}</Note>
            </Panel>
          </BlurFade>
        </ModuleGate>

        <ModuleGate module="style">
          <BlurFade delay={delay()} className="lg:col-span-2">
            <Panel title={<>风格强弱<DateTag date={camps[0]?.source_date} pageDate={env.trade_date} /></>} hint="成长、红利、大盘三类风格谁强谁弱，近期怎么变"
              action={campsWithSeries.length > 0 ? <DayChip hover={styleHover} date={styleHover == null ? camps[0]?.source_date : styleX(styleHover)} /> : undefined}>
              {camps.length > 0 && (
                <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-3 lg:col-span-5 lg:grid-cols-1 xl:grid-cols-3">
                    {camps.map((c, i) => {
                      const sv = Array.isArray(c.strength_series) ? (c.strength_series as unknown[]).map((x) => (typeof x === 'number' ? x : null)) : undefined
                      const v = styleHover != null && sv ? sv[styleHover] : num(c.strength_score)
                      return (
                        <TrendTile key={c.key} label={`${c.label}${c.index_name ? ` · ${c.index_name}` : ''}`} value={v} format={{ minimumFractionDigits: 1, maximumFractionDigits: 1 }} color={STYLE_COLORS[i % STYLE_COLORS.length]}
                          sub={styleHover == null ? `标准分（20 日） ${fmt.signed(c.z_score, 3)}` : styleX(styleHover)} series={sv} hover={styleHover} onHover={setStyleHover} delay={0.3 + i * 0.07} />
                      )
                    })}
                  </div>
                  <div className="min-w-0 lg:col-span-7">
                    {campsWithSeries.length > 0 && (
                      <>
                        <div className="mb-1 flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-ink-3">
                          {campsWithSeries.map((c) => <span key={c.key} className="flex items-center gap-1.5" onMouseEnter={() => setStyleHot(c.key)} onMouseLeave={() => setStyleHot(null)}><i className="inline-block h-0.5 w-3.5 rounded" style={{ background: STYLE_COLORS[camps.indexOf(c) % STYLE_COLORS.length] }} />{c.label}</span>)}
                        </div>
                        <SeriesChart data={styleData} xKey="n" height={220} series={campsWithSeries.map((c) => ({ key: c.key, label: c.label, color: STYLE_COLORS[camps.indexOf(c) % STYLE_COLORS.length], type: 'line' as const, opacity: styleHot && styleHot !== c.key ? 0.2 : 1, width: styleHot === c.key ? 2.6 : 1.5 }))}
                          endLabels={campsWithSeries.length <= 4} onFocusKey={setStyleHot}
                          valueFormat={(v) => v.toFixed(1)} yDomain={[0, 100]} onHover={setStyleHover} xTickFormat={(v) => (/^\d{4}-/.test(String(v)) ? String(v).slice(5) : String(v))} />
                      </>
                    )}
                  </div>
                </div>
              )}
              <Note>强度分 0–100，越高表示这类风格相对越强；缺数的交易日不连线、不补值；三类风格按固定顺序展示，不按强度排序。</Note>
            </Panel>
          </BlurFade>
        </ModuleGate>

        {canOpen5 && open5 && (
          <BlurFade delay={delay()} className="lg:col-span-2">
            <Panel title={<>开盘五分钟<DateTag date={open5.trade_date} pageDate={env.trade_date} /></>} hint="开盘 5 分钟有多少股票在涨，这个方向有没有保持到收盘"
              action={open5Hist.length > 1 ? <DayChip hover={o5Hover} date={o5Hover == null ? open5.trade_date : open5Hist[o5Hover]?.trade_date} /> : undefined}>
              <div className="grid grid-cols-2 gap-3 xl:grid-cols-4">
                {OPEN5.map((m, i) => {
                  const v = o5Row?.[m.key] as number | null | undefined
                  const series = open5Hist.map((r) => r[m.key] as number | null)
                  return (
                    <TrendTile key={m.key} label={m.label} value={v} text={v == null ? PENDING : undefined} format={pctFmt} muted={o5Partial && o5Hover == null} color={m.color} delay={0.3 + i * 0.07}
                      sub={o5Row ? m.sub(o5Row) : undefined} series={series.filter((x) => x != null).length >= 2 ? series : undefined} hover={o5Hover} onHover={setO5Hover} />
                  )
                })}
              </div>
              {o5Partial && <p className="mt-3 text-xs text-ink-3">{o5Hover != null && o5Row?.trade_date ? `${o5Row.trade_date} 覆盖不全` : '当日覆盖不全'}：应覆盖 {fmt.num(o5Row.expected_stock_count, 0)} 只，开盘头 5 分钟数据可用的有 {fmt.num(o5Row.open5_ready_count, 0)} 只（覆盖率 {((o5Row.coverage_ratio as number) * 100).toFixed(1)}%）{o5Uncovered && `；${o5Uncovered}不计入`}，数值仅供参考。</p>}
              {/* 临时：中台方案 D 统一重算 09-07 至 11-10 之前，这段前后算法不同、覆盖率有台阶（12-07 总控定）。重算完成后删掉这句 */}
              {open5Hist.some((r) => { const t = String(r.trade_date).slice(0, 10); return t >= '2026-09-07' && t <= '2026-11-10' }) && <p className="mt-2 text-xs text-ink-3">09-07 至 11-10 这一段前后用的计算方法不同，数值暂时不能直接比较，统一重算后会更新。</p>}
              <Note>怎么读：第一项是开盘 5 分钟时上涨股票的占比，越高表示开盘上涨越普遍。「延续」是开盘不跌、收盘也不跌的股票占比，「过度反应」是开盘不跌、收盘却下跌的占比；延续越高，说明开盘的方向越多地保持到了收盘。覆盖率是开盘头 5 分钟数据可用的股票数（分钟线齐全，且 20 日量能基准够用）占沪深上市股票数的比例，不含北交所，只反映数据完整程度，不代表市场表现。上市不满 20 个交易日的新股，还凑不齐 20 日量能基准，所以会算进「不完整」，这不是数据坏了。</Note>
            </Panel>
          </BlurFade>
        )}

        {valHasData && (
          <ModuleGate module="valuation">
            <BlurFade delay={delay()}>
              <Panel title="估值端统计" hint="全市场股票现在的估值，和近 90 日比是高还是低" className="h-full">
                <BulletBar label="全市场市盈率中位数" value={num(val.current_pe_median)} marker={num(val.hist_90d_pe_median)} markerLabel="近 90 日中位数" format={(v) => fmt.num(v)} />
                <div className="mt-4 grid grid-cols-2 gap-3">
                  <TrendTile label="破净股占比" text={val.break_ratio_pct == null ? PENDING : `${fmt.num(val.break_ratio_pct, 2)}%`} />
                  <TrendTile label="相对近 90 日中位数的折价" text={val.discount_pct == null ? PENDING : `${fmt.num(val.discount_pct, 2)}%`} />
                </div>
                <Note>破净股占比：越高表示跌破净资产的股票越多。折价比例：正值表示当前估值低于近 90 日水平，负值表示高于。</Note>
              </Panel>
            </BlurFade>
          </ModuleGate>
        )}

        {bc && (
          <ModuleGate module="bottom">
            <BlurFade delay={delay()}>
              <Panel title="底部条件观察" hint={`三项观察值各自和固定阈值的对比 · 样本 ${fmt.num(bc.history_obs, 0)} 个交易日`} className="h-full">
                <div className="space-y-4">
                  {(bc.conditions || []).map((c: any) => <BulletBar key={c.key} label={c.condition_label ? `${c.label} · ${c.condition_label}` : c.label} value={num(c.value)} marker={num(c.threshold)} markerLabel="阈值" format={(v) => fmt.num(v, 1)} />)}
                </div>
                <Note>怎么读：横条是当日观察值，金色刻度是阈值，名称后面标出比较结果。三项观察值都是 0–100，越高表示该项的压力越低。「已达到阈值」表示观察值在阈值上，「接近阈值」表示略低于阈值，「未达到阈值」表示明显低于，观察值或阈值缺失为「数据不足」。{bc.note || '只说明当日数值在阈值的哪一侧，不构成状态预测'}。</Note>
              </Panel>
            </BlurFade>
          </ModuleGate>
        )}

        {deriv.length > 0 && (
          <ModuleGate module="derivatives">
            <BlurFade delay={delay()} className="lg:col-span-2">
              <Panel title="股指衍生品原始指标" hint={`原始值与标准分；暂时缺的显示「${PENDING}」，品种本来没有的显示「—」`}>
                <div className="-mx-2 overflow-x-auto">
                  <table className="w-full min-w-[760px] text-sm">
                    <thead>
                      <tr className="border-b border-[var(--c-line-strong)] text-xs text-ink-3">
                        <th className="px-2 py-2 text-left font-normal">品种</th><th className={th}>基差</th><th className={th}>基差标准分（60 日）</th><th className={th}>持仓比</th>
                        <th className={th}>认沽认购比</th><th className={th}>认沽认购比标准分（60 日）</th><th className={th}>成交持仓比标准分（60 日）</th><th className="px-2 py-2 text-left font-normal">数据日</th>
                      </tr>
                    </thead>
                    <tbody>
                      {deriv.map((r) => {
                        const cell = (f: string, digits: number) => (r[f] != null ? fmt.num(r[f] as number, digits)
                          : isAbsent(r, f) ? <span className="text-ink-3" title="该品种没有这一项">—</span> : <span className="text-ink-3">{PENDING}</span>)
                        return (
                          <tr key={r.instrument} className="border-b last:border-0 transition-colors hover:bg-surface-hover">
                            <td className="px-2 py-2">{INST_LABEL[r.instrument] || r.instrument}</td>
                            <td className={td}>{cell('basis_value', 3)}</td><td className={td}>{cell('basis_zscore_60d', 2)}</td><td className={td}>{cell('position_ratio', 3)}</td>
                            <td className={td}>{cell('pcr_value', 3)}</td><td className={td}>{cell('pcr_zscore_60d', 2)}</td><td className={td}>{cell('oi_volume_crowding_zscore_60d', 2)}</td>
                            <td className="tnum px-2 py-2">{r.basis_source_date || r.position_source_date || '—'}</td>
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                </div>
                <Note>标准分 0 为近期平均水平，±1 以内是多数交易日的范围，只描述历史相对水平。</Note>
              </Panel>
            </BlurFade>
          </ModuleGate>
        )}
      </div>
    </PageFrame>
  )
}
