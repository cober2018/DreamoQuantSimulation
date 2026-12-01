// 支付结果页：只看服务端订单状态（服务端必要时向渠道主动查单），不使用浏览器跳回时 URL 上带的任何支付参数
import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import { PageHead } from '@/components/shell/PageHead'
import { Panel } from '@/components/shell/Panel'
import { Notice } from '@/components/shell/Notice'
import { Button } from '@/components/ui/button'
import { api, reloadMe } from '@/lib/auth'
import { dateOf, yuan } from '@/lib/format'
import { HELD_REASON, statusText } from '@/lib/pay'

export function Component() {
  const [params] = useSearchParams()
  const no = params.get('order') || ''
  const [o, setO] = useState<any>(null)
  const [err, setErr] = useState('')
  const [tries, setTries] = useState(0)
  async function load() {
    const r = await api('GET', `/api/v1/orders/${encodeURIComponent(no)}`)
    if (!r.ok) { setErr(r.data.detail || '订单查询失败'); return null }
    setO(r.data); setErr('')
    if (r.data.status === 'paid') await reloadMe()
    return r.data
  }
  useEffect(() => {
    if (!no) return
    let n = 0
    let stop = false
    const tick = async () => {
      const d = await load()
      n += 1; setTries(n)
      if (!stop && d && d.status === 'pending' && n < 20) setTimeout(tick, 3000)
    }
    void tick()
    return () => { stop = true }
  }, [no])
  const pending = o?.status === 'pending'
  return (
    <section className="max-w-[640px]">
      <PageHead title="支付结果" />
      <Panel>
        {!no ? <p className="text-sm text-ink-3">缺少订单号。</p> : err ? <Notice tone="error">{err}</Notice> : !o ? <p className="text-sm text-ink-3">正在查询…</p> : (
          <div className="grid gap-3 text-sm">
            <div className="text-[20px]">{statusText(o)}</div>
            <div className="text-ink-3">订单 {o.order_no} · {o.plan_name} · ¥{yuan(o.amount_cents)}</div>
            {o.status === 'paid' && o.fulfillment === 'granted' && <Notice>已开通「{o.plan_name}」，可在“我的账号”查看到期时间。</Notice>}
            {o.fulfillment === 'held' && <Notice tone="warn">款项已收到，但会员没有自动开通（{HELD_REASON[o.held_reason] || '需要人工核实'}）。我们会尽快处理，或按原路退款。</Notice>}
            {pending && <p className="text-ink-3">{tries < 20 ? '正在确认支付结果，请稍候…' : '暂未查到支付结果。如已付款，请稍后在“我的订单”查看；未付款的订单 15 分钟后自动关闭。'}</p>}
            {o.status === 'closed' && <p className="text-ink-3">订单已关闭（{dateOf(o.closed_at)}），未扣款。如需购买请重新下单。</p>}
            <div className="flex flex-wrap gap-2">
              {pending && <Button variant="outline" onClick={() => void load()}>我已支付，刷新</Button>}
              <Button asChild variant="outline"><Link to="/orders">我的订单</Link></Button>
              <Button asChild variant="outline"><Link to="/plans">返回会员套餐</Link></Button>
            </div>
          </div>
        )}
      </Panel>
    </section>
  )
}
