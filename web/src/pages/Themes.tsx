import { useRef, useState } from 'react'
import { Link } from 'react-router'
import { PageFrame } from '@/components/shell/PageFrame'
import { Panel } from '@/components/shell/Panel'
import { DateInput } from '@/components/shell/DateInput'
import { IndGate, ModuleGate } from '@/components/shell/Gates'
import { DayChip } from '@/components/charts/DayChip'
import { TierBoard, type Tier } from '@/components/charts/TierBoard'
import { Input } from '@/components/ui/input'
import { RankBars } from '@/components/charts/RankBars'
import { TrendTile } from '@/components/charts/TrendTile'
import { BlurFade } from '@/components/fx/blur-fade'
import { APPEAR_WINDOW, collapseKeeping } from '@/lib/expand'
import { DAY_GAP, NO_DATA, gapNote } from '@/lib/gaps'
import { fmt, exportQuery } from '@/lib/api'
import { HIGH_TIER, sealRate, tierHeight } from '@/lib/limitStructure'
import { useModule } from '@/lib/queries'

type Hist = { trade_date: string; missing?: boolean; limit_up_count?: number | null; limit_down_count?: number | null; broken_board_count?: number | null; max_ladder?: string | null; max_limit_times?: number | null }
type Kind = 'count' | 'rate' | 'board'

export function Component() {
  const [tradeDate, setTradeDate] = useState('')
  const [hover, setHover] = useState<number | null>(null)
  const { env, loading, load } = useModule('themes', { trade_date: tradeDate || undefined })
  const data = env.data
  const st = data?.structure ?? null
  // 家数为 0 的档不列（12-06 用户报：当天没有 4 板以上的股票，「高板」一行照常列出；跌停的「4连跌停及以上」同样）。
  // 家数缺失（null）的档保留，显示「—」，不当作没有
  const tiers: Tier[] = ((data?.board_tiers || []) as Tier[]).filter((t) => t.count !== 0)
  // 跌停梯队与名单由中台字段提供；接口没有该字段时为 undefined，页面显示「待接入」，不当作没有跌停
  const downTiers: Tier[] | null = Array.isArray(data?.limit_down_tiers) ? (data.limit_down_tiers as Tier[]).filter((t) => t.count !== 0) : null
  const [kw, setKw] = useState('')
  const [allThemes, setAllThemes] = useState(false)
  // ZW-7：只在「展开」时加一，作为下方面板 layout 的 layoutDependency（数据刷新、悬停时不测量、不做 FLIP）
  const [layoutRev, setLayoutRev] = useState(0)
  const bump = () => setLayoutRev((n) => n + 1)
  const [themesFading, setThemesFading] = useState(false)
  const themesAt = useRef(0)
  const toggleThemes = (btn: HTMLElement) => {
    if (themesFading) return
    if (!allThemes) { themesAt.current = performance.now(); bump(); setAllThemes(true); return }
    collapseKeeping(btn, setThemesFading, () => setAllThemes(false))
  }
  const matchN = [...tiers, ...(downTiers || [])].reduce((n, t) => n + (kw.trim() ? (t.stocks || []).filter((s) => s.stock_name?.includes(kw.trim())).length : 0), 0)
  const hasNames = [...tiers, ...(downTiers || [])].some((t) => (t.stocks || []).length > 0)
  const themes: any[] = data?.themes || []
  const scopeNote = `${data?.stock_list_scope || '个股名单和上方的计数都只统计沪深 A 股，不含 ST、*ST 股票和北交所'}。`

  // 历史按交易日升序；前一日取当前交易日的前一条，缺当日记录时不做对比
  const hist: Hist[] = [...(data?.history || [])].sort((a: Hist, b: Hist) => a.trade_date.localeCompare(b.trade_date))
  const recent = hist.slice(-10)
  const prevIdx = hist.findIndex((h) => h.trade_date === env.trade_date)
  const prevDay = prevIdx > 0 ? hist[prevIdx - 1] : null
  // max_limit_times 是当日实际最高连板（中台 12-07）。没有这个字段时才退回从档名解析，4 档以上仍是「高板」
  const exactMax = st?.max_limit_times ?? null
  const maxBoard = exactMax ?? (() => {
    const hs = tiers.filter((t) => (t.count ?? 0) > 0).map((t) => tierHeight(t.tier)).filter((n): n is number => n != null)
    return hs.length ? Math.max(...hs) : null
  })()

  const defs: { key: string; label: string; ind: string; kind: Kind; tone?: 'up' | 'down'; color: string; cur: number | null; field: (h: Hist) => number | null }[] = st ? [
    { key: 'limit-up', label: '涨停', ind: 'themes.structure.limit_up_count', kind: 'count', tone: 'up', color: 'var(--c-up)', cur: st.limit_up_count, field: (h) => h.limit_up_count ?? null },
    { key: 'limit-down', label: '跌停', ind: 'themes.structure.limit_down_count', kind: 'count', tone: 'down', color: 'var(--c-down)', cur: st.limit_down_count, field: (h) => h.limit_down_count ?? null },
    { key: 'broken', label: '炸板', ind: 'themes.structure.broken_board_count', kind: 'count', color: 'var(--c-series-4)', cur: st.broken_board_count, field: (h) => h.broken_board_count ?? null },
    { key: 'seal-rate', label: '封板率', ind: 'themes.structure.broken_board_rate', kind: 'rate', color: 'var(--c-series-3)', cur: sealRate(st.limit_up_count, st.broken_board_count), field: (h) => sealRate(h.limit_up_count, h.broken_board_count) },
    { key: 'max-board', label: '最高连板', ind: 'themes.structure.ladder', kind: 'board', color: 'var(--c-series-5)', cur: maxBoard, field: (h) => h.max_limit_times ?? tierHeight(h.max_ladder) },
  ] : []

  // 涨停个股按所属行业归类，覆盖当日全部涨停股；默认列前 15 个行业，其余可展开
  const rankedThemes = themes.filter((t) => t.up_count != null).sort((a, b) => b.up_count - a.up_count)
  const topThemes = allThemes ? rankedThemes : rankedThemes.slice(0, 15)
  const coverage = data?.theme_coverage as { classified?: number | null; total?: number | null } | undefined
  const counts = defs.filter((k) => k.kind === 'count')
  const tiles = defs.filter((k) => k.kind !== 'count')
  const subOf = (k: (typeof defs)[number], cur: number | null, prev: number | null) => {
    // 当日缺数写「当日数据暂缺」；前一日没有数据时只写「—」；没有变化时写「与前一日相同」，不写「0 板」「+0」
    if (cur == null) return DAY_GAP
    if (prev == null) return '—'
    const d = k.kind === 'rate' ? (cur - prev) * 100 : cur - prev
    if (Number(d.toFixed(k.kind === 'rate' ? 1 : 0)) === 0) return '与前一日相同'
    const unit = k.kind === 'rate' ? ' 个百分点' : k.kind === 'board' ? ' 板' : ''
    return `较前一日 ${d > 0 ? '+' : ''}${fmt.num(d, k.kind === 'rate' ? 1 : 0)}${unit}`
  }
  const curOf = (k: (typeof defs)[number]) => (hover == null ? k.cur : k.field(recent[hover]))
  const prevOf = (k: (typeof defs)[number]) => (hover == null ? (prevDay ? k.field(prevDay) : null) : hover > 0 ? k.field(recent[hover - 1]) : null)
  const shownDate = hover == null ? env.trade_date : recent[hover]?.trade_date

  return (
    <PageFrame exportQuery={exportQuery('themes', { trade_date: tradeDate })} title="题材与涨跌结构" question="当日涨停、跌停、炸板如何分布，连板和涨停集中在哪些行业？" env={env} loading={loading} onRetry={load} onJump={setTradeDate}
      tools={<DateInput value={tradeDate || env.trade_date || ''} onChange={setTradeDate} />}>
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {/* 所选日期股票池没有数据（structure 为空）时整块照样显示，写「该日暂无数据」，不显示 0、也不悄悄藏起来 */}
        {(defs.length > 0 || (!loading && !!data && !st)) && (
          <ModuleGate module="structure">
            <BlurFade className="lg:col-span-2">
              <Panel title="涨停结构" hint="当日涨停、跌停、炸板家数，以及封板率和最高连板的近 10 日走势" action={recent.length > 1 ? <DayChip hover={hover} date={shownDate} /> : undefined}>
                {!st ? <p role="status" className="text-sm text-ink-3">{NO_DATA}</p> : <div className="grid grid-cols-1 gap-3 lg:grid-cols-12">
                  {/* 涨停、跌停、炸板的家数和走势在市场总览已有，这里只留一行数字 */}
                  <dl className="grid grid-cols-3 gap-3 rounded-md border bg-background/50 p-3 lg:col-span-5">
                    {counts.map((k) => (
                      <IndGate key={k.key} ind={k.ind}>
                        <div>
                          <dt className="text-xs text-ink-3">{k.label}</dt>
                          <dd className={`num-display mt-1 text-[26px] leading-none ${k.tone === 'up' ? 'text-up' : k.tone === 'down' ? 'text-down' : ''}`}>{curOf(k) ?? <span className="text-ink-3">—</span>}</dd>
                          <dd className="tnum mt-1 text-[11px] text-ink-3">{subOf(k, curOf(k), prevOf(k))}</dd>
                        </div>
                      </IndGate>
                    ))}
                    <p className="col-span-3 text-[11px] text-ink-3">单位：只；不含 ST、北交所。三项的近 20 日走势见<Link to="/overview" className="mx-0.5 text-primary underline">市场总览</Link>。</p>
                  </dl>
                  <div className="grid grid-cols-2 gap-3 lg:col-span-7">
                    {tiles.map((k, i) => {
                      const cur = curOf(k)
                      const series = recent.map(k.field)
                      return (
                        <IndGate key={k.key} ind={k.ind}>
                          <TrendTile label={k.label} value={cur} color={k.color} delay={0.3 + i * 0.07} sub={subOf(k, cur, prevOf(k))}
                            format={k.kind === 'rate' ? { style: 'percent', minimumFractionDigits: 1, maximumFractionDigits: 1 } : undefined}
                            text={k.kind === 'board' && cur != null ? `${cur} 板${(hover == null ? exactMax != null : recent[hover]?.max_limit_times != null) || cur < HIGH_TIER ? '' : '及以上'}` : undefined}
                            series={series.filter((v) => v != null).length >= 2 ? series : undefined} hover={hover} onHover={setHover}
                            dates={recent.map((h) => h.trade_date)} />
                        </IndGate>
                      )
                    })}
                  </div>
                </div>}
                {st && recent.length > 1 && <p className="mt-3 text-[11px] text-ink-3">移到曲线上可回看近 {recent.length} 日中的任意一天。{gapNote(recent)}封板率越高，表示涨停后封住的越多、炸板越少。{exactMax != null ? '最高连板是当日涨停个股里实际最高的连板数。' : '最高连板最多显示到「4 板及以上」：数据源的梯队只分首板、2 连板、3 连板、4 板及以上四档，4 板以上没有拆到具体几连板。'}</p>}
              </Panel>
            </BlurFade>
          </ModuleGate>
        )}

        <ModuleGate module="structure">
          <BlurFade delay={0.08} className="lg:col-span-2" layout="position" layoutDependency={layoutRev}>
            <Panel title={<>涨停梯队{kw.trim() && <small className="ml-2 text-xs font-normal text-primary">匹配 {matchN} 只</small>}</>} hint={hasNames ? '按实际连板数分档（不含 ST、北交所），每档列出个股的名称、代码、当日涨跌幅、首次封板时间和最近封板时间' : '按实际连板数分档（不含 ST、北交所）'}
              action={hasNames ? <Input value={kw} onChange={(e) => setKw(e.target.value)} placeholder="按名称高亮，如 东方" aria-label="按名称高亮" className="h-8 w-44 text-xs" /> : undefined}>
              {tiers.length ? <TierBoard tiers={tiers} kind="up" keyword={kw} label="涨停梯队" onExpand={bump} /> : <p className="text-sm text-ink-3">{!st ? NO_DATA : '当日暂无连板数据。'}</p>}
              {tiers.length > 0 && !tiers.some((t) => (t.stocks || []).length > 0) && <p className="mt-3 text-[11px] text-ink-3">涨停个股名单（代码、名称、涨幅、首封时间）：数据待更新。</p>}
              {tiers.some((t) => (t.stocks || []).length > 0) && <p className="mt-3 text-[11px] leading-relaxed text-ink-3">{scopeNote}每档内按当日涨跌幅从高到低排列。涨跌幅后面是首次封板时间，和它不同时再写最近一次封板时间；没给的留空，不补 0。名单是交易所涨跌停的事实记录。</p>}
            </Panel>
          </BlurFade>
          <BlurFade delay={0.11} className="lg:col-span-2" layout="position" layoutDependency={layoutRev}>
            <Panel title="跌停梯队" hint={downTiers ? '按实际连续跌停天数分档（不含 ST、北交所），每档列出个股的名称、代码、当日涨跌幅和封板时间' : '按实际连续跌停天数分档（不含 ST、北交所）'}>
              {downTiers === null ? <p className="text-sm text-ink-3">{st?.limit_down_count != null && <>当日跌停 <b className="tnum font-medium text-down">{st.limit_down_count}</b> 只。</>}连续跌停天数和跌停个股名单：数据待更新。</p>
                : downTiers.length === 0 ? <p className="text-sm text-ink-3">当日没有跌停个股。</p>
                : <TierBoard tiers={downTiers} kind="down" keyword={kw} label="跌停梯队" onExpand={bump} />}
              {downTiers !== null && downTiers.length > 0 && (
                <p className="mt-3 text-[11px] leading-relaxed text-ink-3">{scopeNote}每档内按当日跌幅从大到小排列。封板时间给出时显示在涨跌幅后面，没给的留空，不补 0。
                  {st?.limit_down_count != null && downTiers.reduce((n, t) => n + (t.count ?? 0), 0) !== st.limit_down_count && '数据源修订中，名单与计数暂不一致。'}</p>
              )}
            </Panel>
          </BlurFade>
        </ModuleGate>

        <ModuleGate module="themes">
          <BlurFade delay={0.14} className="lg:col-span-2" layout="position" layoutDependency={layoutRev}>
            <Panel title="涨停个股的行业分布" className="h-full"
              hint={coverage?.total ? `按涨停个股所属行业归类，共 ${rankedThemes.length} 个行业，覆盖当日 ${coverage.classified ?? '—'} / ${coverage.total} 只涨停股` : `按涨停个股所属行业归类，共 ${rankedThemes.length} 个行业`}>
              {topThemes.length
                ? <RankBars rows={topThemes.map((t) => ({ name: t.industry, value: t.up_count }))} label="各行业涨停只数"
                  appearFrom={performance.now() - themesAt.current < APPEAR_WINDOW ? 15 : undefined} fadingFrom={themesFading ? 15 : undefined} />
                : <p className="text-sm text-ink-3">当日没有涨停个股的行业归类数据。</p>}
              {rankedThemes.length > 15 && (
                <button type="button" aria-expanded={allThemes} onClick={(e) => toggleThemes(e.currentTarget)} className="mt-3 cursor-pointer text-xs text-primary hover:underline">
                  {allThemes ? '只看前 15 个行业' : `展开全部 ${rankedThemes.length} 个行业（其余 ${rankedThemes.length - 15} 个合计 ${rankedThemes.slice(15).reduce((n, t) => n + t.up_count, 0)} 只）`}
                </button>
              )}
              <p className="mt-3 text-[11px] leading-relaxed text-ink-3">单位：只。按涨停个股所属行业归类，不是概念题材。个别行业名称较短，按原样显示。</p>
            </Panel>
          </BlurFade>
        </ModuleGate>
      </div>
    </PageFrame>
  )
}
