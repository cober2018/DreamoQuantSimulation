// 公开价格页（ZS-141）：未登录可看。数据只来自 /api/v1/meta/pricing：
// 已上架的正式套餐（价格、天数、按同等级 30 天套餐折算的每月价和节省额，都是整数分），以及各等级按当前生效权限算出的权益。
// 页面只展示，不下单；付费开关打开后按钮才指向 /plans（没登录先去登录）。
import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Check } from 'lucide-react'
import { Link } from 'react-router'
import { EmptyState } from '@/components/site/EmptyState'
import { SiteShell } from '@/components/site/SiteShell'
import { HaloSegmented } from '@/components/fx/halo-segmented'
import { Button } from '@/components/ui/button'
import { PRICING_BUTTONS, PRICING_EXTRAS } from '@/intro/content'
import { useSession } from '@/lib/auth'
import { REVIEW_ENTRY_OPEN } from '@/review/entry'

interface Plan { name: string; role: string; role_label: string; duration_days: number; price_cents: number; note: string
  per_month_cents: number | null; save_cents: number | null; save_pct: number | null }
interface Tier { role: string; label: string; pages: string[]; history_days: number; max_sessions: number
  detail: boolean; members: boolean; export: boolean; mcp: boolean }
interface Pricing { plans: Plan[]; tiers: Tier[]; payment_enabled: boolean; service_wechat: string | null }

// 金额只用整数分拼字符串，不经过浮点
function yuan(cents: number): string {
  const int = Math.floor(cents / 100).toLocaleString('zh-CN')
  return `¥${int}.${String(cents % 100).padStart(2, '0')}`
}


// 12-04 用户要求改版：参照常见的套餐页，顶部切换月卡 / 季卡 / 年卡，免费、VIP、SVIP 三张卡片并排，
// 每张卡片写价格和权益清单；页面上不放登录、注册按钮
const PERIODS = [{ days: 30, key: 'm', label: '月卡', unit: '月' }, { days: 90, key: 'q', label: '季卡', unit: '季' }, { days: 365, key: 'y', label: '年卡', unit: '年' }] as const
type PeriodKey = (typeof PERIODS)[number]['key']

// 每个等级能用什么：只列这一级有的（价格页只写已经能用的权益）
function features(t: Tier): string[] {
  return [
    ...t.pages,
    `近 ${t.history_days} 个交易日历史`,
    ...(t.detail ? ['下钻明细'] : []),
    ...(t.members ? ['行业成分股统计'] : []),
    ...(t.export ? ['数据导出（CSV）'] : []),
    ...(t.mcp ? ['MCP 数据服务'] : []),
    `同时在线 ${t.max_sessions} 处`,
    ...(PRICING_EXTRAS[t.role] ? [PRICING_EXTRAS[t.role]] : []),
  ]
}

// 折扣：和同等级 30 天套餐按月数比（季卡 3 个月、年卡 12 个月），四舍五入到「几折」；没有折扣不写
function discount(plans: Plan[], days: number): string | null {
  const months = days === 90 ? 3 : days === 365 ? 12 : 0
  if (!months) return null
  const ratios = [...new Set(plans.map((p) => p.role))].map((role) => {
    const base = plans.find((p) => p.role === role && p.duration_days === 30)
    const it = plans.find((p) => p.role === role && p.duration_days === days)
    return base && it ? Math.round((it.price_cents / (base.price_cents * months)) * 10) : null
  }).filter((r): r is number => r != null)
  return ratios.length && ratios.every((r) => r === ratios[0]) && ratios[0] < 10 ? `${ratios[0]} 折` : null
}

function TierCard({ t, plan, unit, action, highlight }: { t: Tier; plan: Plan | null; unit: string; action: React.ReactNode; highlight?: boolean }) {
  const free = t.role === 'free'
  return (
    <li className={`flex flex-col rounded-[var(--r-3)] border bg-[var(--c-surface)] p-6 ${highlight ? 'border-[var(--c-accent)]' : 'border-[var(--c-line)]'}`}>
      <h2 className="text-[length:var(--fs-lg)] font-semibold">{t.label}</h2>
      <p className="tnum mt-5 flex items-baseline gap-1">
        {free ? <span className="text-[40px] font-semibold leading-none">¥0</span>
          : plan ? <><span className="text-[40px] font-semibold leading-none">{yuan(plan.price_cents).replace(/\.00$/, '')}</span><span className="text-[length:var(--fs-sm)] text-ink-2">/{unit}</span></>
            : <span className="text-[length:var(--fs-md)] text-ink-3">暂无此档</span>}
      </p>
      <p className="tnum mt-2 min-h-[1.5em] text-[length:var(--fs-sm)] text-ink-3">
        {free ? '免费使用' : plan && plan.duration_days !== 30 && plan.per_month_cents != null ? `${plan.duration_days} 天 · 折合每月 ${yuan(plan.per_month_cents)}` : plan ? `${plan.duration_days} 天` : ''}
      </p>
      <div className={action ? 'mt-4 h-9' : 'mt-4 h-9 max-[899px]:hidden'}>{action}</div>
      <ul className="mt-5 grid gap-2.5 border-t border-[var(--c-line)] pt-5 text-[length:var(--fs-sm)] text-ink-2">
        {features(t).map((f) => (
          <li key={f} className="flex items-start gap-2"><Check aria-hidden className="mt-[3px] size-4 shrink-0 text-[var(--c-accent)]" />{f}</li>
        ))}
      </ul>
    </li>
  )
}

export function Component() {
  const user = useSession((s) => s.user)
  const [period, setPeriod] = useState<PeriodKey>('m')
  const q = useQuery({
    queryKey: ['meta-pricing'], staleTime: 60_000, retry: 1,
    queryFn: async (): Promise<Pricing> => {
      const r = await fetch('/api/v1/meta/pricing')
      if (!r.ok) throw new Error(String(r.status))
      return r.json()
    },
  })
  const data = q.data
  const p = PERIODS.find((x) => x.key === period)!
  // 付费卡片的按钮：没开放购买时灰色不可点；开放后已登录直接去下单，没登录先去登录、登录完回到下单页
  const buy = !data?.payment_enabled
    ? <Button size="sm" variant="outline" disabled className="w-full">{PRICING_BUTTONS.soon}</Button>
    : <Button asChild size="sm" className="w-full"><Link to={user ? '/plans' : '/login?next=%2Fplans'}>{PRICING_BUTTONS.buy}</Link></Button>
  const periods = data ? PERIODS.filter((x) => data.plans.some((pl) => pl.duration_days === x.days)) : []

  return (
    <SiteShell>
      <div className="text-center">
        <p className="mb-3 text-[length:var(--fs-xs)] tracking-[var(--tr-caps)] text-[var(--c-accent-ink)]">价格与权益</p>
        <h1 className="text-[clamp(32px,4vw,48px)] font-normal leading-[1.15]" style={{ fontFamily: 'var(--font-display)' }}>会员与价格</h1>
        <p className="mx-auto mt-3 max-w-[40em] text-[length:var(--fs-md)] leading-[var(--lh-loose)] text-ink-2">
          不同等级能看的数据不同。价格以本页为准。
        </p>
      </div>

      {q.isPending ? (
        <p role="status" className="py-16 text-center text-ink-3">加载中…</p>
      ) : q.isError || !data ? (
        <EmptyState title="价格暂时无法加载" desc="请稍后刷新页面。" />
      ) : (
        <>
          {periods.length > 1 && (
            <div className="mt-[var(--s-7)] flex justify-center">
              <HaloSegmented items={periods.map((x) => {
                const off = discount(data.plans, x.days)
                return { value: x.key, label: <>{x.label}{off && <span className="ml-1 text-[var(--c-accent-ink)]">{off}</span>}</> }
              })} value={period} onValueChange={(v) => setPeriod(v as PeriodKey)} translucent={false} className="[&_button]:whitespace-nowrap [&_button]:px-5" />
            </div>
          )}
          {data.plans.length === 0 && <EmptyState title="价格还没公布" desc="下面是各等级能看什么。" />}
          <ul className="mt-[var(--s-6)] grid grid-cols-3 gap-4 max-[899px]:grid-cols-1">
            {data.tiers.map((t) => (
              <TierCard key={t.role} t={t} unit={p.unit} highlight={t.role === 'svip'}
                plan={data.plans.find((pl) => pl.role === t.role && pl.duration_days === p.days) ?? null}
                action={t.role === 'free' ? null : buy} />
            ))}
          </ul>

          <ul className="mx-auto mt-[var(--s-7)] max-w-[46em] list-disc space-y-1.5 pl-5 text-[length:var(--fs-sm)] leading-[var(--lh-base)] text-ink-3">
            <li>这里只提供市场数据和历史统计，不构成投资建议。</li>
            {REVIEW_ENTRY_OPEN && <li>复盘工作台（按步骤生成一段带当日数据的提示词，复制到你常用的大模型里做盘后复盘）：会员可用。</li>}
            <li>购买和退款规则见<Link to="/terms" className="text-primary underline-offset-4 hover:underline">《用户协议》</Link>。</li>
            <li>订单、退款、发票问题：{data.service_wechat ? `微信服务号「${data.service_wechat}」或 ` : ''}business@dreamotech.cn。</li>
          </ul>
        </>
      )}
    </SiteShell>
  )
}
