import { useMemo, useState, type ReactElement, type ReactNode } from 'react'
import { Link } from 'react-router'
import NumberFlow from '@number-flow/react'
import { motion } from 'motion/react'
import { ArrowUpRight, Lock } from 'lucide-react'
import { PageFrame } from '@/components/shell/PageFrame'
import { DateInput } from '@/components/shell/DateInput'
import { Panel } from '@/components/shell/Panel'
import { PAGE_ICONS } from '@/components/shell/pageIcons'
import { FluidSparkline, Sparkline } from '@/components/charts/Sparkline'
import { GAP_TEXT } from '@/components/charts/HoverTip'
import { MiniBars } from '@/components/charts/MiniBars'
import { ReviewBoard, type ReviewDay } from '@/components/charts/ReviewBoard'
import { sealRate } from '@/lib/limitStructure'
import { BreadthCard, type BreadthRow } from '@/components/charts/BreadthCard'
import BorderBeam from '@/components/fx/border-beam'
import { BlurFade } from '@/components/fx/blur-fade'
import GlowHover from '@/components/fx/glow-hover'
import { fmt, exportQuery } from '@/lib/api'
import { useCan, useSession } from '@/lib/auth'
import { PAGES } from '@/lib/pageCatalog'
import { useModule, useParticipationObservation, useSupplementQuery } from '@/lib/queries'
import { useModuleAccess } from '@/stores/moduleAccess'
import { cn } from '@/lib/utils'
import { markCard } from '@/lib/cardVt'

const dirClass = (v: number | null | undefined) => (fmt.dir(v) === 'rise' ? 'text-up' : fmt.dir(v) === 'fall' ? 'text-down' : '')
const PENDING = '数据待更新'
const fixed2 = (v: number | null | undefined) => (v == null ? '—' : v.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 }))
const CARD = 'h-full rounded-lg border bg-card p-5 shadow-[var(--shadow-1)] sm:p-6'
// 首屏指数卡固定列这四个：上证、沪深 300、创业板、中证 1000
const BENCH = ['000001.SH', '000300.SH', '399006.SZ', '000852.SH']
const INDEX_NAMES: Record<string, string> = { '000300.SH': '沪深300' }
const Eyebrow = ({ children }: { children: ReactNode }) => <div className="text-xs tracking-[0.08em] text-accent-ink">{children}</div>

export function Component() {
  const [tradeDate, setTradeDate] = useState('')
  const [tvHover, setTvHover] = useState<number | null>(null)
  const td = tradeDate || undefined
  const { env, loading, load } = useModule('overview', { trade_date: td })
  const idxOverview = useSupplementQuery('index_overview', td).data
  const idxHistory = useSupplementQuery('index_history', td).data
  const limitHist = useSupplementQuery('limit_history', td).data
  const breadthHist = useSupplementQuery('breadth_history', td).data
  const turnoverHist = useSupplementQuery('participation_history', td).data
  const can = useCan()
  const user = useSession((s) => s.user)
  const observation = useParticipationObservation(td, can('page.participation')).data
  const restricted = useModuleAccess((s) => s.restricted)
  const show = (ind: string) => !restricted.includes(`overview.market.${ind}`)

  const d = env.data || {}
  const turnoverBillion: number | null = observation?.total_amount_billion ?? null
  const idxRows: any[] = idxOverview?.rows || []
  const idxRowsOf = (code: string) => (idxHistory?.rows || []).filter((r) => r.index_code === code)
  const closes = (code: string) => idxRowsOf(code).map((r) => r.close as number)
  // 迷你线悬停（ZS-166）：日期取同一组行，收盘点位两位小数
  const closeTip = (code: string) => ({ dates: idxRowsOf(code).map((r) => r.date as string), tipFormat: (v: number) => `收盘 ${fixed2(v)}` })
  const bench = idxRows.find((r) => r.index_code === d.index_code)
  const benchRows = BENCH.map((code) => idxRows.find((r) => r.index_code === code)).filter(Boolean) as any[]
  const turnoverRows: any[] = turnoverHist?.rows || []
  const limitRows = (limitHist?.rows || []) as { trade_date: string; missing?: boolean; limit_up_count?: number | null; limit_down_count?: number | null; broken_board_count?: number | null }[]
  const breadthRows = (breadthHist?.rows || []) as (BreadthRow & { turnover_yi?: number | null; up_turnover_share?: number | null })[]
  // 上涨个股成交额占比（0–1）按日期取，给成交额柱子标出上涨部分（12-03）
  const shareOf = new Map(breadthRows.map((r) => [r.trade_date, r.up_turnover_share ?? null]))
  const todayShare: number | null = d.up_turnover_share ?? null
  // 成交额柱、悬停的大数字、20 日均值用同一组数：先取涨跌家数序列的精确值 turnover_yi（和卡片当日值同一个数），
  // 那天没有再用参与度序列的 turnover（和近 60 日回看同一口径）
  const exactOf = new Map(breadthRows.map((r) => [r.trade_date, r.turnover_yi ?? null]))
  const tvDates = turnoverRows.map((r) => String(r.date).slice(0, 10))
  const tvVals: (number | null)[] = turnoverRows.map((r, i) => { const v = exactOf.get(tvDates[i]) ?? r.turnover; return v != null && Number.isFinite(v) ? v : null })
  // 20 日均值（12-04 用户要求叠在卡片柱子上）：取截至当天、有数的最近 20 个交易日的平均，缺数的日子跳过、不当 0。
  // 缺数那一天本身不画点（线在那里断开），之后照常接着画；有数的日子凑不满 20 天的开头几天不画（ZS-166：以前要求窗口里 20 天都有数，缺一天后面 20 天的线全没了）
  const turnoverMa20 = tvVals.map((v, i) => {
    if (v == null) return null
    const win = tvVals.slice(0, i + 1).filter((x): x is number => x != null).slice(-20)
    return win.length === 20 ? win.reduce((a, b) => a + b, 0) / 20 : null
  })
  // 柱子悬停：卡片的大数字、上涨股成交、右上角日期都换成那一天（和其他卡一样）；缺数日大数字写「暂缺」
  const tvDay = tvHover == null ? null : { date: tvDates[tvHover], turnover: tvVals[tvHover], share: shareOf.get(tvDates[tvHover]) ?? null }
  const cardTurnover = tvDay ? tvDay.turnover : turnoverBillion
  const todayTurnover: number | null = turnoverBillion ?? d.turnover_yi ?? null
  const maxDrawdown = Math.max(...idxRows.map((r) => Math.abs(r.drawdown_pct ?? 0)), 0.0001)

  // 首屏三张卡：每张卡受各自指标权限控制，被裁掉的不渲染
  const hero: { id: string; el: ReactElement }[] = []
  if (show('index_change_pct')) hero.push({ id: 'index', el: (
    <BorderBeam radius={12} duration={10} size={64} className="h-full">
      <div className={CARD}>
        {benchRows.length > 0 ? (
          <>
            <Eyebrow>主要指数 · 当日涨跌</Eyebrow>
            <ul className="mt-3 space-y-2.5">
              {benchRows.map((r, i) => (
                <li key={r.index_code} className="@container flex flex-wrap items-center gap-x-3 gap-y-2">
                  <span className="w-[68px] shrink-0 text-sm">{r.index_name || r.index_code}</span>
                  <span className="order-last min-w-0 basis-full @[340px]:order-none @[340px]:min-w-[80px] @[340px]:flex-1 @[340px]:basis-0">{closes(r.index_code).length > 1 && <FluidSparkline values={closes(r.index_code)} height={26} delay={0.2 + i * 0.06} label={`${r.index_name || r.index_code} 近 60 日收盘走势`} {...closeTip(r.index_code)} />}</span>
                  <span className="tnum w-[72px] shrink-0 text-right text-xs text-ink-3">{fixed2(r.close)}</span>
                  <span className={cn('num-display w-[76px] shrink-0 text-right text-[22px] leading-none', dirClass(r.return_1d_pct))}>{r.return_1d_pct == null ? <span className="text-xs text-ink-3">{PENDING}</span> : fmt.signedPct(r.return_1d_pct)}</span>
                </li>
              ))}
            </ul>
            <div className="mt-3 text-[11px] text-ink-3">曲线为近 60 日收盘，中间一列为收盘点位。更多指数见下方「主要指数一览」。</div>
          </>
        ) : (
          <>
            <Eyebrow>基准指数 · {bench?.index_name || INDEX_NAMES[d.index_code] || ''}</Eyebrow>
            <div className={cn('num-display mt-2 text-[44px] leading-none', dirClass(d.index_change_pct))}>
              {d.index_change_pct == null ? '—' : <NumberFlow value={d.index_change_pct} format={{ signDisplay: 'exceptZero', minimumFractionDigits: 2, maximumFractionDigits: 2 }} suffix="%" />}
            </div>
            <div className="tnum mt-2 text-xs text-ink-3">当日涨跌幅 · 其他主要指数{PENDING}</div>
            {closes(d.index_code).length > 1 && <div className="mt-4"><FluidSparkline values={closes(d.index_code)} height={56} area delay={0.2} label="基准指数近 60 日收盘走势" {...closeTip(d.index_code)} /><div className="mt-1 text-[11px] text-ink-3">近 {closes(d.index_code).length} 日收盘</div></div>}
          </>
        )}
      </div>
    </BorderBeam>
  ) })
  if (d.up_count != null && (show('up_ratio') || show('up_count') || show('down_count'))) hero.push({ id: 'breadth', el: (
    <BreadthCard className={CARD} today={d} rows={breadthRows} show={show} />
  ) })
  if (show('turnover_yi')) hero.push({ id: 'turnover', el: (
    <div className={CARD}>
      <div className="flex items-center justify-between"><Eyebrow>沪深京三市成交额 <span className="tracking-normal text-ink-3">含 ST</span></Eyebrow>{tvDay && <span data-tile-day className="tnum rounded-full border border-primary/50 bg-accent px-2 py-px text-[11px]">回看 {tvDay.date}</span>}</div>
      <div className="mt-2 flex items-baseline gap-1.5">
        <span className="num-display text-[44px] leading-none">{cardTurnover == null ? (tvDay ? <span className="inline-flex h-[44px] items-end text-2xl text-ink-3">{GAP_TEXT}</span> : '—') : <NumberFlow value={Math.round(cardTurnover)} />}</span>
        {!(tvDay && cardTurnover == null) && <span className="text-sm text-ink-3">亿元</span>}
      </div>
      {/* 回看缺数日时这一行照常占位、写「当日数据暂缺」：行高不变，柱子不跟着上下移、指针下的日子不跳 */}
      {show('up_turnover_share') && (tvDay || todayTurnover != null) && (
        <div className="mt-1 text-xs">{(tvDay ? tvDay.turnover != null && tvDay.share != null : todayShare != null)
          ? <><span className="text-up">上涨股成交 {Math.round((tvDay ? tvDay.turnover! : todayTurnover!) * (tvDay ? tvDay.share! : todayShare!)).toLocaleString('zh-CN')} 亿</span><span className="text-ink-3">（{((tvDay ? tvDay.share! : todayShare!) * 100).toFixed(1)}%）</span></>
          : <span className="text-ink-3">上涨股成交：当日数据暂缺</span>}</div>
      )}
      {turnoverRows.length > 1 && <div className="mt-4"><MiniBars values={tvVals} line={turnoverMa20} parts={show('up_turnover_share') ? tvDates.map((dt) => shareOf.get(dt) ?? null) : undefined} onHover={setTvHover} height={56} label="近 60 日三市成交额"
        dates={tvDates} tipFormat={(v) => `${Math.round(v).toLocaleString('zh-CN')} 亿元`}
        tipExtra={(i) => (turnoverMa20[i] != null ? ` · 20 日均 ${Math.round(turnoverMa20[i]!).toLocaleString('zh-CN')} 亿元` : '')} /><div className="mt-1 flex justify-between text-[11px] text-ink-3"><span>近 {turnoverRows.length} 日</span><span className="flex items-center gap-3">{turnoverMa20.some((v) => v != null) && <span className="flex items-center gap-1"><i className="inline-block h-0.5 w-3 rounded bg-[var(--c-series-1)]" />20 日均值</span>}</span></div></div>}
    </div>
  ) })

  const more = PAGES.filter((p) => p.key !== 'overview')

  // 近 60 日回看（12-03 用户要求，和首页演示同一块）：成交额、涨跌家数取涨跌家数序列，涨停、跌停、炸板取涨停序列；
  // 日期取两边的并集，最近 60 个交易日。缺数留空：涨停序列里补出来的整天缺口（missing）照样标出
  // 成交额底数：先取涨跌家数序列的 turnover_yi（中台 12-04 起为精确值，和卡片 total_amount 同一个数），那天没有再用参与度序列（该视图中台下次发布前仍取整到百亿）
  const reviewDays: ReviewDay[] = useMemo(() => {
    const t = new Map(turnoverRows.map((r) => [String(r.date).slice(0, 10), r.turnover as number | null | undefined]))
    const b = new Map(breadthRows.map((r) => [r.trade_date, r]))
    const l = new Map(limitRows.map((r) => [r.trade_date, r]))
    const ds = [...new Set([...b.keys(), ...l.keys()])].filter(Boolean).sort().slice(-60)
    return ds.map((d) => {
      const x = b.get(d), y = l.get(d)
      const up = x?.up_count ?? null, down = x?.down_count ?? null
      const lu = y?.limit_up_count ?? null, br = y?.broken_board_count ?? null
      return { d, turnover: x?.turnover_yi ?? t.get(d) ?? null, up_share: x?.up_turnover_share ?? null, up, down, ratio: x?.up_ratio ?? null, limit_up: lu, limit_down: y?.limit_down_count ?? null,
        broken: br, seal: sealRate(lu, br), missing: !!y?.missing || (!x && !y) }
    })
  }, [breadthRows, limitRows, turnoverRows])

  return (
    <PageFrame exportQuery={exportQuery('overview', { trade_date: tradeDate })} title="市场总览" question="今天市场发生了什么？" env={env} loading={loading} onRetry={load} onJump={setTradeDate}
      tools={<DateInput value={tradeDate || env.trade_date || ''} onChange={setTradeDate} />}>
      <GlowHover className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3" maskSize={520} glowIntensity={0.08}
        items={hero.map((h, i) => ({ id: h.id, element: <div><BlurFade delay={i * 0.07} className="h-full">{h.el}</BlurFade></div>, overlayElement: <div className="rounded-lg border" /> }))} />

      {reviewDays.length > 1 && (
        <BlurFade delay={0.18} className="mt-4">
          <section aria-labelledby="review-h">
            <h2 id="review-h" className="mb-2 text-[15px] font-medium">近 {reviewDays.length} 日回看 <small className="ml-2 text-xs font-normal text-ink-3">拖动日期，四个数字和两张图一起切到那一天</small></h2>
            <ReviewBoard days={reviewDays} className="bg-card p-5 shadow-[var(--shadow-1)] sm:p-6" />
          </section>
        </BlurFade>
      )}

      <div className="mt-4 grid grid-cols-1 gap-4 xl:grid-cols-12">
        {idxRows.length > 0 && (
          <BlurFade delay={0.2} className="xl:col-span-12">
            <Panel title="主要指数一览" hint="今天各主要指数怎么样，离一年高点多远" className="h-full">
              <p className="mb-1 text-[11px] text-ink-3 sm:hidden">左右滑动查看全部列 →</p>
              <div className="-mx-2 overflow-x-auto">
                <table className="w-full min-w-[620px] text-sm">
                  <thead>
                    <tr className="border-b border-[var(--c-line-strong)] text-xs text-ink-3">
                      <th className="px-2 py-2 text-left font-normal">指数</th><th className="px-2 text-right font-normal">收盘（点）</th><th className="px-2 text-right font-normal">当日涨跌</th>
                      <th className="px-2 text-right font-normal">20 日涨跌</th><th className="px-2 text-left font-normal">距一年高点回撤</th><th className="px-2 text-left font-normal">60 日走势</th>
                    </tr>
                  </thead>
                  <tbody>
                    {idxRows.map((r, i) => (
                      <tr key={r.index_code} className="border-b last:border-0 transition-colors hover:bg-surface-hover">
                        <td className="px-2 py-2.5">{r.index_name || r.index_code} <span className="tnum ml-1 text-xs text-ink-3">{r.index_code}</span></td>
                        <td className="tnum px-2 text-right">{fixed2(r.close)}</td>
                        <td className={cn('tnum px-2 text-right', dirClass(r.return_1d_pct))}>{r.return_1d_pct == null ? PENDING : fmt.signedPct(r.return_1d_pct)}</td>
                        <td className={cn('tnum px-2 text-right', dirClass(r.return_20d_pct))}>{r.return_20d_pct == null ? PENDING : fmt.signedPct(r.return_20d_pct)}</td>
                        <td className="px-2">
                          {r.drawdown_pct == null ? <span className="text-ink-3">{PENDING}</span> : (
                            <div className="flex items-center gap-2">
                              <span className="tnum w-14 shrink-0 text-right">{fmt.signedPct(r.drawdown_pct)}</span>
                              <span className="h-1.5 w-20 overflow-hidden rounded-full bg-secondary"><motion.i className="block h-full rounded-full bg-[var(--c-viz-5)]" initial={{ width: 0 }} animate={{ width: `${(Math.abs(r.drawdown_pct) / maxDrawdown) * 100}%` }} transition={{ duration: 0.7, delay: 0.35 + i * 0.05, ease: 'easeOut' }} /></span>
                            </div>
                          )}
                        </td>
                        <td className="px-2">{closes(r.index_code).length > 1 ? <Sparkline values={closes(r.index_code)} width={112} height={28} delay={0.3 + i * 0.06} label={`${r.index_name || r.index_code} 近 60 日走势`} {...closeTip(r.index_code)} /> : <span className="text-ink-3">{PENDING}</span>}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="mt-3 text-[11px] leading-relaxed text-ink-3">涨跌和回撤是历史表现与相对位置的统计，不代表未来收益或上涨概率。</p>
            </Panel>
          </BlurFade>
        )}
        {idxRows.length === 0 && idxOverview !== undefined && (
          <BlurFade delay={0.2} className="xl:col-span-12">
            <Panel title="主要指数一览" hint="今天各主要指数怎么样，离一年高点多远" className="h-full"><p className="text-sm text-ink-3">{PENDING}，请稍后刷新。</p></Panel>
          </BlurFade>
        )}
      </div>


      <BlurFade delay={0.38} className="mt-8">
        <h2 className="mb-3 text-[15px] font-medium">更多数据</h2>
        <GlowHover className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4" maskSize={380} glowIntensity={0.1}
          items={more.map((p) => {
            const Icon = PAGE_ICONS[p.key]
            return {
              id: p.key,
              overlayElement: <div className="rounded-lg border" />,
              element: (
                <Link to={can(p.perm) ? p.path : `/locked/${p.key}`} viewTransition
                  onClick={(e) => { if (!e.metaKey && !e.ctrlKey && !e.shiftKey && e.button === 0) markCard(e.currentTarget.querySelector<HTMLElement>('[data-card-title]'), p.key, [p.path, `/locked/${p.key}`]) }}
                  className="group flex h-full flex-col rounded-lg border bg-card p-4 shadow-[var(--shadow-1)] transition-colors hover:border-[var(--c-line-strong)]">
                  <div className="flex items-center gap-2">
                    <span className="grid size-7 place-items-center rounded-md bg-accent text-primary"><Icon size={15} /></span>
                    <span data-card-title={p.key} className="text-sm font-medium">{p.title}</span>
                    {can(p.perm)
                      ? <ArrowUpRight size={14} className="ml-auto text-ink-3 transition-transform group-hover:-translate-y-0.5 group-hover:translate-x-0.5 motion-reduce:transform-none group-hover:text-primary" />
                      : <span className="ml-auto flex items-center gap-1 rounded-full border px-1.5 py-0.5 text-[11px] text-ink-3"><Lock size={10} />{user?.perm_min_role?.[p.perm] || '会员'}</span>}
                  </div>
                  <p className="mt-2 text-xs leading-relaxed text-ink-3">{p.question}</p>
                </Link>
              ),
            }
          })} />
      </BlurFade>
    </PageFrame>
  )
}
