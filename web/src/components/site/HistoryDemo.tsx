// 首页第二屏：历史曲线演示。和登录后市场总览的「近 60 日回看」是同一个组件（ReviewBoard），访客看到的就是登录后真实的操作方式。
// 数据是 intro/data/sample.json 的静态样例，进入视野时从第一天走到最后一天。
import { Link } from 'react-router'
import { ReviewBoard } from '@/components/charts/ReviewBoard'
import type { TileKey } from '@/intro/content'
import { DAYS, RANGE } from '@/intro/sample'

export default function HistoryDemo({ flash }: { flash: { key: TileKey; n: number } | null }) {
  return (
    <ReviewBoard days={DAYS} flash={flash} sweep footer={<>
      <p>样例数据：{RANGE.start} 至 {RANGE.end}，共 {RANGE.n} 个交易日，和平台用的是同一套数据。涨跌家数、上涨占比、成交额是沪深京全部 A 股（含 ST）；涨停、跌停、炸板只含沪深 A 股，不含 ST、北交所。缺数的日子留空，不补 0。</p>
      <Link to="/login?mode=register" className="text-[var(--c-accent-ink)] underline-offset-4 hover:underline">免费注册，查看最新交易日 →</Link>
    </>} />
  )
}
