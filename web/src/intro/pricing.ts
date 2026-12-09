// 价格页的文字和算法（ZS-163，12-06 改版）：页面 Pricing.tsx 和静态正文 scripts/prerender-pages.mjs 共用这一份。
// 权益只从 /api/v1/meta/pricing 的 tiers 推（页面名、历史天数、下钻、成分股、导出、MCP、在线数），只写已经能用的；
// 金额只从 plans 算（整数分），不写死。用平常话，不用「最」「第一」这类词，不写收益、荐股、预测。
import { PRICING_EXTRAS } from './content'

export interface Plan { name: string; role: string; role_label: string; duration_days: number; price_cents: number; note: string
  per_month_cents: number | null; save_cents: number | null; save_pct: number | null }
export interface Tier { role: string; label: string; pages: string[]; history_days: number; max_sessions: number
  detail: boolean; members: boolean; export: boolean; mcp: boolean }

export const PRICING_HERO = {
  eyebrow: '价格与权益',
  title: '收盘后的市场，整理成能回看、能对比的数据',
  sub: '每个交易日 21:30 后更新。免费版看市场整体；VIP 加上参与度、行业轮动和涨停结构；SVIP 还能下钻到成分股、导出数据。',
}

// 公测条：日期和等级都从 /api/v1/meta/trial 读；公测结束（until 为空）时整条不显示
export const trialLine = (label: string, day: string) => `公测期间注册即可免费使用 ${label} 全部功能，至 ${day}。`

export const PRICING_CTA = {
  registerTrial: '免费注册，公测期使用全部功能',
  register: '免费注册',
  use: '去使用',
  account: '我的账号',
  buy: '购买',
  loginToBuy: '登录后购买',
  soon: '即将开放购买',
}

// 每一档写给谁用、档位标签（只写事实，不写「最受欢迎」）
export const TIER_FIT: Record<string, string> = {
  free: '先看看今天市场整体怎么样',
  vip: '每天收盘后复盘参与度、行业轮动和涨停结构',
  svip: '要下钻到成分股、导出数据自己做研究',
}
export const TIER_TAG: Record<string, string> = { vip: '入门推荐', svip: '全部功能' }

// SVIP 卡上单独一块（用户 12-06 定）：不进权益清单；MCP 总开关打开后（tier.mcp=true）才算权益，这块就不显示
export const MCP_SOON = { tag: 'MCP 数据服务 · 即将上线', note: '上线时间以公告为准。' }

// 页面名 → 用结果说这一页能看什么
const PAGE_BENEFIT: Record<string, string> = {
  市场总览: '市场总览：主要指数、沪深京三市成交额和涨跌家数，附带近 60 日回看',
  事件日历: '事件日历：近期的宏观数据和重要事件',
  参与度与资金环境: '参与度与资金环境：成交在升温还是降温，卖压在高位还是低位',
  行业比较与轮动: '行业比较与轮动：资金流向哪些行业，谁在走强、谁在走弱',
  题材与涨跌结构: '题材与涨跌结构：涨停、跌停、炸板家数和连板梯队',
  开盘五分钟与板块统计: '开盘五分钟与板块统计：开盘的涨跌方向有没有保持到收盘',
}

// 交易日换成直观的时长：一周约 5 个交易日，一个月约 21 个，一年约 250 个
export function historySpan(days: number): string {
  if (days < 10) return `约 ${Math.max(1, Math.round(days / 5))} 周`
  if (days < 200) return `约 ${Math.round((days / 21) * 2) / 2} 个月`
  return `约 ${Math.round((days / 250) * 2) / 2} 年`
}
export const historyText = (days: number) => `近 ${days} 个交易日（${historySpan(days)}）可以回看`

// 卡片上 3～5 条：低一档有的先归成一句「X 的全部内容」，再列这一档多出来的
export function benefits(t: Tier, lower: Tier | null): string[] {
  const out: string[] = []
  const newPages = lower ? t.pages.filter((p) => !lower.pages.includes(p)) : t.pages
  if (lower) out.push(`${lower.role === 'free' ? '免费版' : lower.label} 的全部内容`)
  out.push(...newPages.map((p) => PAGE_BENEFIT[p] ?? p))
  if ((t.detail || t.members) && !(lower && (lower.detail || lower.members))) {
    out.push(t.members ? '点开行业，看近期走势和每只成分股的历史统计' : '点开行业，看近期走势')
  }
  if (t.export && !lower?.export) out.push('数据导出 CSV，拿到自己的表格里算')
  out.push(historyText(t.history_days))
  return out
}

// 周期价格：和同等级 30 天套餐按月数比（季卡 3 个月、年卡 12 个月）；省下的钱、折合每月都从接口价格算。
// 折合每月向下取整到元，页面写「约 ¥399」（总控 12-06）
export const PERIODS = [
  { days: 30, key: 'm', label: '月卡', unit: '月', months: 1 },
  { days: 90, key: 'q', label: '季卡', unit: '季', months: 3 },
  { days: 365, key: 'y', label: '年卡', unit: '年', months: 12 },
] as const
export type PeriodKey = (typeof PERIODS)[number]['key']

export interface PeriodPrice { plan: Plan; months: number; fullCents: number | null; saveCents: number; perMonthCents: number | null }
export function periodPrice(plans: Plan[], role: string, days: number): PeriodPrice | null {
  const plan = plans.find((p) => p.role === role && p.duration_days === days)
  if (!plan) return null
  const months = PERIODS.find((p) => p.days === days)?.months ?? 0
  const base = plans.find((p) => p.role === role && p.duration_days === 30)
  if (!base || months <= 1) return { plan, months, fullCents: null, saveCents: 0, perMonthCents: null }
  const full = base.price_cents * months
  return { plan, months, fullCents: full > plan.price_cents ? full : null, saveCents: Math.max(0, full - plan.price_cents),
    perMonthCents: Math.floor(plan.price_cents / months / 100) * 100 }
}

// 切换按钮上的「几折」：各等级折扣一致才写
export function discountLabel(plans: Plan[], days: number): string | null {
  const months = PERIODS.find((p) => p.days === days)?.months ?? 0
  if (months <= 1) return null
  const ratios = [...new Set(plans.map((p) => p.role))].map((role) => {
    const pp = periodPrice(plans, role, days)
    return pp && pp.fullCents ? Math.round((pp.plan.price_cents / pp.fullCents) * 10) : null
  }).filter((r): r is number => r != null)
  return ratios.length && ratios.every((r) => r === ratios[0]) && ratios[0] < 10 ? `${ratios[0]} 折` : null
}

// 金额只用整数分拼字符串，不经过浮点；整元时去掉 .00
export function yuan(cents: number, keepZero = false): string {
  const s = `¥${Math.floor(cents / 100).toLocaleString('zh-CN')}.${String(cents % 100).padStart(2, '0')}`
  return keepZero ? s : s.replace(/\.00$/, '')
}

// 完整对比表：行从 tiers 推；单元格 true=有、false=没有、字符串=有限或说明
export type Cell = boolean | string
export function compareRows(tiers: Tier[]): { label: string; cells: Cell[] }[] {
  const pages = [...new Set(tiers.flatMap((t) => t.pages))]
  const rows: { label: string; cells: Cell[] }[] = pages.map((p) => ({ label: p, cells: tiers.map((t) => t.pages.includes(p)) }))
  rows.push({ label: '下钻明细（行业近期走势）', cells: tiers.map((t) => t.detail) })
  rows.push({ label: '行业成分股逐只统计', cells: tiers.map((t) => t.members) })
  rows.push({ label: '数据导出 CSV', cells: tiers.map((t) => t.export) })
  rows.push({ label: '可以回看的历史', cells: tiers.map((t) => `${t.history_days} 个交易日（${historySpan(t.history_days)}）`) })
  rows.push({ label: '同时在线', cells: tiers.map((t) => `${t.max_sessions} 处`) })
  if (tiers.some((t) => PRICING_EXTRAS[t.role])) rows.push({ label: '优先答复', cells: tiers.map((t) => PRICING_EXTRAS[t.role]?.replace(/^优先答复/, '').replace(/^（(.*)）$/, '$1') || false) })
  rows.push({ label: 'MCP 数据服务', cells: tiers.map((t) => (t.mcp ? true : t.role === 'svip' ? '即将上线' : false)) })
  return rows
}

// 「每一档能看到什么」：真实页面截图（示例数据），配一两句用途；截图放在 public/pricing/。
// 截图由总控用 SVIP 账号在生产上截取（12-06，数据日 2026-12-04，水印已隐藏），开发裁掉侧栏后转 webp；img 为 null 时页面显示占位框
export const SHOWCASE_DATE: string | null = '2026-12-04'
export const SHOWCASE = [
  { role: 'free', title: '市场总览', img: '/pricing/overview.webp' as string | null, w: 1600, h: 1249, alt: '市场总览页面示例截图',
    text: '主要指数、沪深京三市成交额和涨跌家数，一页看完。拖动「近 60 日回看」，四个数字和两张图一起切到之前任意一天。' },
  { role: 'vip', title: '参与度、行业轮动、涨停梯队', img: '/pricing/participation.webp' as string | null, w: 1600, h: 1249, alt: '参与度与资金环境页面示例截图',
    text: '看成交和卖压是在升温还是降温，哪些行业在走强，涨停有多少、封住了多少。' },
  { role: 'svip', title: '行业成分股和数据导出', img: '/pricing/industry-members.webp' as string | null, w: 1600, h: 1030, alt: '行业成分股统计页面示例截图',
    text: '点开一个行业，能看到每只成分股的历史统计，可以按任意一列排序；各数据页可以导出 CSV，拿到自己的表格里再算。' },
]

// FAQ：{TRIAL_DAY} 由页面换成后端给的截止日；公测结束后那一条换成 FAQ_AFTER_TRIAL
export const FAQ: { q: string; a: string }[] = [
  { q: '数据从哪来？每天什么时候更新？', a: '数据由梦氧科技的数据平台每个交易日整理。上海时间 21:30 以后显示当天的数据，在这之前看到的是上一个交易日。个别交易日可能暂缺，页面会标出来，不会拿别的日期的数据代替。' },
  { q: '公测结束后会怎样？', a: '公测到 {TRIAL_DAY} 结束。结束后账号自动回到免费版，可以继续登录使用免费版；需要 VIP 或 SVIP 的内容时，开放购买后再买。' },
  { q: 'VIP 可以升级到 SVIP 吗？差价怎么算？', a: '可以。原来 VIP 没用完的部分折成钱，抵扣 SVIP 的价格，下单前会显示抵扣多少；新会员从付款时开始算。详细规则见《用户协议》。' },
  { q: '季卡、年卡怎么算时间？', a: '按天数开通：月卡 30 天，季卡 90 天，年卡 365 天。同等级续费，到期日往后延。' },
  { q: '「同时在线 2 处」是什么意思？', a: '同一个账号最多同时在 2 个地方保持登录，比如一台电脑和一部手机（网页和小程序都算）。在第 3 个地方登录时，最早登录的那一处会自动退出。SVIP 是 3 处。' },
  { q: '订单和发票有问题找谁？', a: '{SERVICE}发邮件到 business@dreamotech.cn。已支付的订单可以开具发票。' },
  { q: '这是投资建议吗？', a: '不是。这里只提供市场数据和历史统计，不推荐股票，也不预测涨跌。' },
]
export const FAQ_AFTER_TRIAL = { q: '免费版能用多久？', a: '免费版一直可以用，不需要付费。需要 VIP 或 SVIP 的内容时再购买。' }

export function faqFor(trialDay: string | null, service: string | null): { q: string; a: string }[] {
  return FAQ.map((f) => (f.q === '公测结束后会怎样？' && !trialDay ? FAQ_AFTER_TRIAL : f))
    .map((f) => ({ q: f.q, a: f.a.replace('{TRIAL_DAY}', trialDay ?? '').replace('{SERVICE}', service ? `微信服务号「${service}」或` : '') }))
}

// 页脚三行：第二行「购买和退款规则见《用户协议》」是用户定的原句；第三行不提退款（总控 12-06）
export const PRICING_NOTES = {
  disclaimer: '这里只提供市场数据和历史统计，不构成投资建议。',
  terms: ['购买和退款规则见', '《用户协议》', '。'],
  contact: (service: string | null) => `订单、发票问题：${service ? `微信服务号「${service}」或 ` : ''}business@dreamotech.cn。`,
}
