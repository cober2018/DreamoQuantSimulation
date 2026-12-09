// 公开价格页（ZS-141；ZS-163 12-06 改版：讲清每档能做什么、引导注册）。未登录可看。
// 数据：/api/v1/meta/pricing（套餐价格、各等级权益、付费开关）和 /api/v1/meta/trial（公测截止日、试用等级）。
// 文字和算法在 intro/pricing.ts，静态正文（prerender-pages.mjs）用同一份。
// 按钮：开放付款前，没登录的引导免费注册；登录了的给「去使用」「我的账号」；开放付款后付费卡换成购买。
import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Check, ChevronDown, Minus } from 'lucide-react'
import { Link } from 'react-router'
import { EmptyState } from '@/components/site/EmptyState'
import { SiteShell } from '@/components/site/SiteShell'
import { HaloSegmented } from '@/components/fx/halo-segmented'
import { Button } from '@/components/ui/button'
import { useSession } from '@/lib/auth'
import { REVIEW_ENTRY_OPEN } from '@/review/entry'
import {
  benefits, compareRows, discountLabel, faqFor, MCP_SOON, PERIODS, periodPrice, PRICING_CTA, PRICING_HERO, PRICING_NOTES,
  SHOWCASE, SHOWCASE_DATE, TIER_FIT, TIER_TAG, trialLine, yuan,
  type Cell, type PeriodKey, type Plan, type Tier,
} from '@/intro/pricing'

interface Pricing { plans: Plan[]; tiers: Tier[]; payment_enabled: boolean; service_wechat: string | null }
interface Trial { until: number | null; role_label?: string | null }

const REGISTER = '/login?mode=register'

// until 是截止日次日 00:00（北京时间），减 1 秒取截止日（和首页同一规则）
const trialDay = (t?: Trial) => (t?.until ? new Date((t.until - 1) * 1000).toLocaleDateString('sv-SE', { timeZone: 'Asia/Shanghai' }) : null)

function useJson<T>(key: string, url: string) {
  return useQuery({
    queryKey: [key], staleTime: 60_000, retry: 1,
    queryFn: async (): Promise<T> => {
      const r = await fetch(url)
      if (!r.ok) throw new Error(String(r.status))
      return r.json()
    },
  })
}

function CellMark({ v }: { v: Cell }) {
  if (v === true) return <><Check aria-hidden className="mx-auto size-4 text-[var(--c-accent)]" /><span className="sr-only">有</span></>
  if (v === false) return <><Minus aria-hidden className="mx-auto size-4 text-ink-3/60" /><span className="sr-only">没有</span></>
  return <span className="tnum text-ink-2">{v}</span>
}

function TierCard({ t, lower, plans, days, unit, action, note }: {
  t: Tier; lower: Tier | null; plans: Plan[]; days: number; unit: string; action: React.ReactNode; note?: string
}) {
  const free = t.role === 'free'
  const pp = free ? null : periodPrice(plans, t.role, days)
  const tag = TIER_TAG[t.role]
  const top = t.role === 'svip'
  return (
    <li className={`relative flex flex-col rounded-[var(--r-3)] border bg-[var(--c-surface)] p-6 ${top ? 'border-[var(--c-accent)] shadow-[var(--shadow-1)]' : 'border-[var(--c-line)]'}`}>
      <div className="flex items-center gap-2">
        <h2 className="text-[length:var(--fs-lg)] font-semibold">{free ? '免费版' : t.label}</h2>
        {tag && <span className={`rounded-full px-2 py-0.5 text-[11px] ${top ? 'bg-[var(--c-accent)] text-[var(--c-on-accent)]' : 'border border-[var(--c-line-strong)] text-ink-2'}`}>{tag}</span>}
      </div>
      <p className="mt-2 min-h-[3em] text-[length:var(--fs-sm)] leading-[var(--lh-base)] text-ink-2">{TIER_FIT[t.role]}</p>

      <div className="tnum mt-4 min-h-[88px]">
        {free ? (
          <><p className="flex items-baseline gap-1"><span className="text-[40px] font-semibold leading-none">¥0</span></p>
            <p className="mt-2 text-[length:var(--fs-sm)] text-ink-3">一直免费</p></>
        ) : pp ? (
          <>
            <p className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
              <span className="text-[40px] font-semibold leading-none">{yuan(pp.plan.price_cents)}</span>
              <span className="text-[length:var(--fs-sm)] text-ink-2">/{unit}</span>
              {pp.fullCents && <s className="text-[length:var(--fs-sm)] text-ink-3">{yuan(pp.fullCents)}</s>}
            </p>
            <p className="mt-2 text-[length:var(--fs-sm)] text-ink-3">
              {pp.perMonthCents != null ? <>折合每月约 {yuan(pp.perMonthCents)}</> : `${pp.plan.duration_days} 天`}
              {pp.saveCents > 0 && <span className="ml-2 font-medium text-[var(--c-accent-ink)]">比按月付省 {yuan(pp.saveCents)}</span>}
            </p>
          </>
        ) : <p className="text-[length:var(--fs-md)] text-ink-3">暂无此档</p>}
      </div>

      <div className="mt-4">{action}</div>
      <p className="mt-2 min-h-[1.25em] text-center text-[11px] text-ink-3">{note}</p>

      <ul className="mt-4 grid gap-2.5 border-t border-[var(--c-line)] pt-5 text-[length:var(--fs-sm)] leading-[var(--lh-base)] text-ink-2">
        {benefits(t, lower).map((f) => (
          <li key={f} className="flex items-start gap-2"><Check aria-hidden className="mt-[3px] size-4 shrink-0 text-[var(--c-accent)]" /><span>{f}</span></li>
        ))}
      </ul>

      {top && !t.mcp && (
        <div className="mt-auto pt-5">
          <div className="rounded-[var(--r-2)] border border-dashed border-[var(--c-line-strong)] px-3 py-2.5 text-[length:var(--fs-xs)]">
            <span className="font-medium text-foreground">{MCP_SOON.tag}</span>
            <span className="ml-1 text-ink-3">{MCP_SOON.note}</span>
          </div>
        </div>
      )}
    </li>
  )
}

export function Component() {
  const user = useSession((s) => s.user)
  const [period, setPeriod] = useState<PeriodKey>('y')
  const [openTable, setOpenTable] = useState(false)
  const q = useJson<Pricing>('meta-pricing', '/api/v1/meta/pricing')
  const tq = useJson<Trial>('meta-trial', '/api/v1/meta/trial')
  const data = q.data
  const day = trialDay(tq.data)
  const trialLabel = tq.data?.role_label || ''
  const inTrial = !!(day && trialLabel)
  const pay = !!data?.payment_enabled

  // 首屏主按钮
  const hero = user ? (
    <div className="flex flex-wrap justify-center gap-3">
      <Button asChild size="lg" className="h-11 px-6 font-semibold"><Link to="/overview">{PRICING_CTA.use}</Link></Button>
      <Button asChild size="lg" variant="outline" className="h-11 px-6"><Link to="/account">{PRICING_CTA.account}</Link></Button>
    </div>
  ) : (
    <Button asChild size="lg" className="h-11 px-6 font-semibold"><Link to={REGISTER}>{inTrial ? PRICING_CTA.registerTrial : PRICING_CTA.register}</Link></Button>
  )

  // 卡片按钮：返回 [按钮, 按钮下的一行小字]
  const cardAction = (t: Tier): [React.ReactNode, string | undefined] => {
    const full = 'w-full'
    if (t.role === 'free') {
      return user ? [<Button key="u" asChild variant="outline" className={full}><Link to="/overview">{PRICING_CTA.use}</Link></Button>, undefined]
        : [<Button key="r" asChild variant="outline" className={full}><Link to={REGISTER}>{PRICING_CTA.register}</Link></Button>, undefined]
    }
    if (pay) {
      return user ? [<Button key="b" asChild className={full}><Link to="/plans">{PRICING_CTA.buy}</Link></Button>, undefined]
        : [<Button key="l" asChild className={full}><Link to="/login?next=%2Fplans">{PRICING_CTA.loginToBuy}</Link></Button>, undefined]
    }
    if (inTrial) {
      return user ? [<Button key="u" asChild variant={t.role === 'svip' ? 'default' : 'outline'} className={full}><Link to="/overview">{PRICING_CTA.use}</Link></Button>, `公测期可用，${PRICING_CTA.soon}`]
        : [<Button key="r" asChild variant={t.role === 'svip' ? 'default' : 'outline'} className={full}><Link to={REGISTER}>{PRICING_CTA.registerTrial}</Link></Button>, PRICING_CTA.soon]
    }
    return [<Button key="s" variant="outline" disabled className={full}>{PRICING_CTA.soon}</Button>, undefined]
  }

  const periods = data ? PERIODS.filter((x) => data.plans.some((pl) => pl.duration_days === x.days)) : []
  const p = PERIODS.find((x) => x.key === period && periods.some((y) => y.key === x.key)) ?? periods[0] ?? PERIODS[0]
  const tiers = data?.tiers ?? []

  return (
    <SiteShell>
      <div className="text-center">
        <p className="mb-3 text-[length:var(--fs-xs)] tracking-[var(--tr-caps)] text-[var(--c-accent-ink)]">{PRICING_HERO.eyebrow}</p>
        <h1 className="mx-auto max-w-[22em] text-balance text-[clamp(28px,4vw,44px)] font-normal leading-[1.25]" style={{ fontFamily: 'var(--font-display)' }}>{PRICING_HERO.title}</h1>
        <p className="mx-auto mt-4 max-w-[38em] text-[length:var(--fs-md)] leading-[var(--lh-loose)] text-ink-2">{PRICING_HERO.sub}</p>
        {inTrial && (
          <p className="mx-auto mt-6 inline-flex max-w-full items-center gap-2 rounded-full border border-[var(--c-accent)]/40 bg-[var(--c-accent)]/[0.08] px-4 py-2 text-[length:var(--fs-sm)] text-foreground">
            <span aria-hidden className="size-1.5 shrink-0 rounded-full bg-[var(--c-accent)]" />{trialLine(trialLabel, day!)}
          </p>
        )}
        <div className="mt-6">{hero}</div>
      </div>

      {q.isPending ? (
        <p role="status" className="py-16 text-center text-ink-3">加载中…</p>
      ) : q.isError || !data ? (
        <EmptyState title="价格暂时无法加载" desc="请稍后刷新页面。" />
      ) : (
        <>
          {periods.length > 1 && (
            <div className="mt-[var(--s-8)] flex justify-center">
              <HaloSegmented items={periods.map((x) => {
                const off = discountLabel(data.plans, x.days)
                return { value: x.key, label: <>{x.label}{off && <span className="ml-1 text-[var(--c-accent-ink)]">{off}</span>}</> }
              })} value={p.key} onValueChange={(v) => setPeriod(v as PeriodKey)} translucent={false} className="[&_button]:whitespace-nowrap [&_button]:px-5" />
            </div>
          )}
          {data.plans.length === 0 && <EmptyState title="价格还没公布" desc="下面是各等级能看什么。" />}
          <ul className="mt-[var(--s-6)] grid grid-cols-3 gap-4 max-[899px]:grid-cols-1">
            {tiers.map((t, i) => {
              const [action, note] = cardAction(t)
              return <TierCard key={t.role} t={t} lower={i > 0 ? tiers[i - 1] : null} plans={data.plans} days={p.days} unit={p.unit} action={action} note={note} />
            })}
          </ul>

          {/* 每一档能看到什么：真实页面截图（示例数据） */}
          <section className="mt-[var(--s-9)]" aria-labelledby="show-h">
            <h2 id="show-h" className="text-center text-[clamp(22px,2.6vw,30px)] font-normal" style={{ fontFamily: 'var(--font-display)' }}>每一档能看到什么</h2>
            {SHOWCASE_DATE && <p className="mt-2 text-center text-[length:var(--fs-sm)] text-ink-3">截图为 {SHOWCASE_DATE} 的历史数据示例。</p>}
            <div className="mt-[var(--s-6)] grid gap-[var(--s-7)]">
              {SHOWCASE.filter((s) => tiers.some((t) => t.role === s.role)).map((s, i) => {
                const t = tiers.find((x) => x.role === s.role)!
                return (
                  <figure key={s.role} className={`grid items-center gap-6 md:grid-cols-12 ${i % 2 ? 'md:[&>div:first-child]:order-2' : ''}`}>
                    <div className="overflow-hidden rounded-[var(--r-3)] border border-[var(--c-line)] bg-[var(--c-surface)] shadow-[var(--shadow-1)] md:col-span-7">
                      {s.img ? <img src={s.img} alt={s.alt} loading="lazy" decoding="async" width={s.w} height={s.h} className="block h-auto w-full" />
                        : <div className="grid aspect-[16/10] place-items-center bg-[var(--c-bg)] p-6 text-center text-[length:var(--fs-sm)] text-ink-3">截图位置：{s.alt.replace('示例截图', '')}<br />（待用生产数据截取）</div>}
                    </div>
                    <figcaption className="md:col-span-5">
                      <p className="text-[length:var(--fs-xs)] tracking-[var(--tr-caps)] text-[var(--c-accent-ink)]">{t.role === 'free' ? '免费版' : t.label}{t.role !== 'free' && ' 起'}</p>
                      <h3 className="mt-1 text-[length:var(--fs-lg)] font-semibold">{s.title}</h3>
                      <p className="mt-2 text-[length:var(--fs-md)] leading-[var(--lh-loose)] text-ink-2">{s.text}</p>
                    </figcaption>
                  </figure>
                )
              })}
            </div>
          </section>

          {/* 完整对比，默认收起 */}
          <section className="mt-[var(--s-9)]" aria-labelledby="cmp-h">
            <div className="flex justify-center">
              <Button variant="outline" aria-expanded={openTable} aria-controls="cmp-table" onClick={() => setOpenTable((v) => !v)} className="gap-1.5">
                <span id="cmp-h">{openTable ? '收起完整对比' : '查看完整对比'}</span>
                <ChevronDown aria-hidden className={`size-4 transition-transform ${openTable ? 'rotate-180' : ''}`} />
              </Button>
            </div>
            {openTable && (
              <div id="cmp-table" className="-mx-2 mt-[var(--s-5)] overflow-x-auto px-2">
                <table className="w-full min-w-[560px] text-[length:var(--fs-sm)]">
                  <thead>
                    <tr className="border-b border-[var(--c-line-strong)] text-ink-3">
                      <th className="py-2.5 pr-3 text-left font-normal">内容</th>
                      {tiers.map((t) => <th key={t.role} className="w-[22%] px-2 py-2.5 text-center font-medium text-foreground">{t.role === 'free' ? '免费版' : t.label}</th>)}
                    </tr>
                  </thead>
                  <tbody>
                    {compareRows(tiers).map((r) => (
                      <tr key={r.label} className="border-b border-[var(--c-line)] last:border-0">
                        <th scope="row" className="py-2.5 pr-3 text-left font-normal text-ink-2">{r.label}</th>
                        {r.cells.map((c, i) => <td key={tiers[i].role} className="px-2 py-2.5 text-center">{<CellMark v={c} />}</td>)}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          {/* 常见问题 */}
          <section className="mx-auto mt-[var(--s-9)] max-w-[46em]" aria-labelledby="faq-h">
            <h2 id="faq-h" className="text-center text-[clamp(22px,2.6vw,30px)] font-normal" style={{ fontFamily: 'var(--font-display)' }}>常见问题</h2>
            <div className="mt-[var(--s-5)] divide-y divide-[var(--c-line)] border-y border-[var(--c-line)]">
              {faqFor(inTrial ? day : null, data.service_wechat).map((f) => (
                <details key={f.q} className="group py-1">
                  <summary className="flex cursor-pointer list-none items-center justify-between gap-4 py-3 text-[length:var(--fs-md)] font-medium [&::-webkit-details-marker]:hidden">
                    {f.q}<ChevronDown aria-hidden className="size-4 shrink-0 text-ink-3 transition-transform group-open:rotate-180" />
                  </summary>
                  <p className="pb-4 text-[length:var(--fs-sm)] leading-[var(--lh-loose)] text-ink-2">
                    {f.a.includes('《用户协议》') ? <>{f.a.split('《用户协议》')[0]}<Link to="/terms" className="text-primary underline-offset-4 hover:underline">《用户协议》</Link>{f.a.split('《用户协议》')[1]}</> : f.a}
                  </p>
                </details>
              ))}
            </div>
          </section>

          <ul className="mx-auto mt-[var(--s-7)] max-w-[46em] list-disc space-y-1.5 pl-5 text-[length:var(--fs-sm)] leading-[var(--lh-base)] text-ink-3">
            <li>{PRICING_NOTES.disclaimer}</li>
            {REVIEW_ENTRY_OPEN && <li>复盘工作台（按步骤生成一段带当日数据的提示词，复制到你常用的大模型里做盘后复盘）：会员可用。</li>}
            <li>{PRICING_NOTES.terms[0]}<Link to="/terms" className="text-primary underline-offset-4 hover:underline">{PRICING_NOTES.terms[1]}</Link>{PRICING_NOTES.terms[2]}</li>
            <li>{PRICING_NOTES.contact(data.service_wechat)}</li>
          </ul>
        </>
      )}
    </SiteShell>
  )
}
