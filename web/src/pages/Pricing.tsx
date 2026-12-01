// 公开价格页（ZS-141）：未登录可看。数据只来自 /api/v1/meta/pricing：
// 已上架的正式套餐（价格、天数、按同等级 30 天套餐折算的每月价和节省额，都是整数分），以及各等级按当前生效权限算出的权益。
// 页面只展示，不下单；付费开关打开后按钮才指向 /plans。
import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router'
import { EmptyState } from '@/components/site/EmptyState'
import { SiteShell } from '@/components/site/SiteShell'
import { Button } from '@/components/ui/button'
import { PRICING_BUTTONS, PRICING_EXTRAS } from '@/intro/content'
import { useSession } from '@/lib/auth'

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

function period(days: number): string {
  return days === 30 ? '/ 月（30 天）' : `/ ${days} 天`
}

function PlanCard({ p, action }: { p: Plan; action: React.ReactNode }) {
  return (
    <li className="flex flex-col gap-3 rounded-[var(--r-3)] border border-[var(--c-line)] bg-[var(--c-surface)] p-5">
      <h3 className="text-[length:var(--fs-md)] font-semibold">{p.name}</h3>
      <p className="tnum">
        <span className="text-[28px] font-semibold leading-none">{yuan(p.price_cents)}</span>
        <span className="ml-1.5 text-[length:var(--fs-sm)] text-ink-2">{period(p.duration_days)}</span>
      </p>
      {p.per_month_cents !== null && (
        <p className="tnum text-[length:var(--fs-sm)] text-ink-2">
          相当于 {yuan(p.per_month_cents)} / 月（按 30 天计）
          {p.save_cents ? <span className="ml-1 text-[var(--c-accent-ink)]">· 比月卡省 {yuan(p.save_cents)}（{p.save_pct}%）</span> : null}
        </p>
      )}
      {p.note && <p className="text-[length:var(--fs-sm)] leading-[var(--lh-base)] text-ink-2">{p.note}</p>}
      <div className="mt-auto pt-1">{action}</div>
    </li>
  )
}

function TierTable({ tiers }: { tiers: Tier[] }) {
  const yes = (b: boolean) => (b ? '有' : '—')
  const rows: [string, (t: Tier) => string][] = [
    ['可看看板', (t) => t.pages.join('、') || '—'],
    ['历史范围', (t) => `近 ${t.history_days} 个交易日`],
    ['下钻明细', (t) => yes(t.detail)],
    ['行业成分股统计', (t) => yes(t.members)],
    ['数据导出（CSV）', (t) => yes(t.export)],
    ...(tiers.some((t) => t.mcp) ? [['MCP 数据服务', (t: Tier) => yes(t.mcp)] as [string, (t: Tier) => string]] : []),
    ['同时在线', (t) => `${t.max_sessions} 处`],
    ...(tiers.some((t) => PRICING_EXTRAS[t.role]) ? [['其他', (t: Tier) => PRICING_EXTRAS[t.role] || '—'] as [string, (t: Tier) => string]] : []),
  ]
  return (
    <>
    {/* 窄屏：每个等级一张卡片，不横向滚动 */}
    <div className="grid gap-3 sm:hidden">
      {tiers.map((t) => (
        <dl key={t.role} className="rounded-[var(--r-3)] border border-[var(--c-line)] bg-[var(--c-surface)] p-4 text-[length:var(--fs-sm)]">
          <p className="mb-2 font-semibold">{t.label}</p>
          {rows.map(([label, f]) => (
            <div key={label} className="grid grid-cols-[7em_1fr] gap-2 border-t border-[var(--c-line)] py-1.5">
              <dt className="text-ink-3">{label}</dt><dd className="break-words text-ink-2">{f(t)}</dd>
            </div>
          ))}
        </dl>
      ))}
    </div>
    <div className="overflow-x-auto max-sm:hidden">
      <table className="w-full min-w-[560px] table-fixed border-collapse text-[length:var(--fs-sm)] leading-[var(--lh-base)]">
        <caption className="sr-only">各等级权益对比</caption>
        <thead>
          <tr>
            <th scope="col" className="w-[22%] border-b border-[var(--c-line)] py-2 pr-3 text-left font-medium text-ink-3">权益</th>
            {tiers.map((t) => <th key={t.role} scope="col" className="border-b border-[var(--c-line)] px-3 py-2 text-left font-semibold">{t.label}</th>)}
          </tr>
        </thead>
        <tbody>
          {rows.map(([label, f]) => (
            <tr key={label}>
              <th scope="row" className="border-b border-[var(--c-line)] py-2 pr-3 text-left align-top font-normal text-ink-3">{label}</th>
              {tiers.map((t) => <td key={t.role} className="break-words border-b border-[var(--c-line)] px-3 py-2 align-top text-ink-2">{f(t)}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
    </>
  )
}

export function Component() {
  const user = useSession((s) => s.user)
  const q = useQuery({
    queryKey: ['meta-pricing'], staleTime: 60_000, retry: 1,
    queryFn: async (): Promise<Pricing> => {
      const r = await fetch('/api/v1/meta/pricing')
      if (!r.ok) throw new Error(String(r.status))
      return r.json()
    },
  })
  const data = q.data
  const action = !user
    ? <Button asChild variant="outline" size="sm"><Link to="/login">{PRICING_BUTTONS.login}</Link></Button>
    : data?.payment_enabled
      ? <Button asChild size="sm"><Link to="/plans">{PRICING_BUTTONS.buy}</Link></Button>
      : <Button size="sm" variant="outline" disabled>{PRICING_BUTTONS.soon}</Button>
  const groups = data ? [...new Set(data.plans.map((p) => p.role))].map((role) => ({
    role, label: data.plans.find((p) => p.role === role)!.role_label, plans: data.plans.filter((p) => p.role === role),
  })) : []

  return (
    <SiteShell>
      <p className="mb-3 text-[length:var(--fs-xs)] tracking-[var(--tr-caps)] text-[var(--c-accent-ink)]">价格与权益</p>
      <h1 className="text-[clamp(32px,4vw,48px)] font-normal leading-[1.15]" style={{ fontFamily: 'var(--font-display)' }}>会员与价格</h1>
      <p className="mt-3 max-w-[40em] text-[length:var(--fs-md)] leading-[var(--lh-loose)] text-ink-2">
        按等级开放市场数据与历史统计。价格以本页为准，下单时按当时的价格计算。
      </p>

      {q.isPending ? (
        <p role="status" className="py-16 text-center text-ink-3">加载中…</p>
      ) : q.isError || !data ? (
        <EmptyState title="价格暂时无法加载" desc="请稍后刷新页面。" />
      ) : (
        <>
          {groups.length === 0 ? (
            <EmptyState title="套餐即将公布" desc="会员套餐和价格正在准备中，公布后会显示在这里。下方是各等级的权益说明。" />
          ) : (
            <div className="mt-[var(--s-7)] grid gap-[var(--s-7)]">
              {groups.map((g) => (
                <section key={g.role} aria-labelledby={`tier-${g.role}`}>
                  <h2 id={`tier-${g.role}`} className="mb-3 text-[length:var(--fs-lg)] font-semibold">{g.label}</h2>
                  <ul className="grid grid-cols-3 gap-4 max-[1099px]:grid-cols-2 max-[639px]:grid-cols-1">
                    {g.plans.map((p) => <PlanCard key={`${p.name}-${p.duration_days}`} p={p} action={action} />)}
                  </ul>
                </section>
              ))}
            </div>
          )}

          <section aria-labelledby="tier-table" className="mt-[var(--s-8)]">
            <h2 id="tier-table" className="mb-3 text-[length:var(--fs-lg)] font-semibold">各等级权益</h2>
            <TierTable tiers={data.tiers} />
          </section>

          <ul className="mt-[var(--s-7)] list-disc space-y-1.5 pl-5 text-[length:var(--fs-sm)] leading-[var(--lh-base)] text-ink-3">
            <li>本平台提供市场已发生事实的汇总和历史统计，不构成任何投资建议、证券推荐或交易指令。</li>
            <li>购买、续期、升级和退款规则以<Link to="/terms" className="text-primary underline-offset-4 hover:underline">《用户协议》</Link>为准。</li>
            <li>咨询订单、退款或发票：{data.service_wechat ? `微信服务号「${data.service_wechat}」或 ` : ''}business@dreamotech.cn。</li>
          </ul>
        </>
      )}
    </SiteShell>
  )
}
