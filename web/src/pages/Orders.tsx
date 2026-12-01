import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router'
import { PageHead } from '@/components/shell/PageHead'
import { Panel } from '@/components/shell/Panel'
import { Button } from '@/components/ui/button'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { api } from '@/lib/auth'
import { dateTimeOf, yuan } from '@/lib/format'
import { CHANNEL_LABEL, statusText } from '@/lib/pay'

export function Component() {
  const qc = useQueryClient()
  const q = useQuery({ queryKey: ['my-orders'], queryFn: () => api('GET', '/api/v1/orders') })
  const items: any[] = q.data?.ok ? q.data.data.items : []
  async function cancel(no: string) {
    await api('POST', `/api/v1/orders/${no}/cancel`)
    await qc.invalidateQueries({ queryKey: ['my-orders'] })
  }
  return (
    <section>
      <PageHead title="我的订单" sub={<Link className="underline" to="/plans">会员套餐</Link>} />
      <Panel>
        {q.isPending ? <p className="py-8 text-center text-ink-3">加载中…</p> : !items.length ? <p className="py-8 text-center text-ink-3">还没有订单。</p> : (
          <Table>
            <TableHeader><TableRow>{['订单号', '套餐', '金额', '支付方式', '状态', '下单时间', ''].map((h, i) => <TableHead key={i}>{h}</TableHead>)}</TableRow></TableHeader>
            <TableBody>
              {items.map((o) => (
                <TableRow key={o.order_no}>
                  <TableCell className="tnum text-xs">{o.order_no}</TableCell><TableCell>{o.plan_name}</TableCell>
                  <TableCell className="tnum">¥{yuan(o.amount_cents)}{(o.credit_cents > 0 || o.voucher_cents > 0) && <div className="text-xs text-ink-3">原价 ¥{yuan(o.list_cents)}{o.credit_cents > 0 && `，抵扣 ¥${yuan(o.credit_cents)}`}{o.voucher_cents > 0 && `，代金券 ¥${yuan(o.voucher_cents)}`}</div>}{o.refunded_cents > 0 && <div className="text-xs text-ink-3">已退 ¥{yuan(o.refunded_cents)}</div>}</TableCell>
                  <TableCell>{CHANNEL_LABEL[o.channel] || o.channel}</TableCell><TableCell>{statusText(o)}</TableCell>
                  <TableCell className="tnum text-xs">{dateTimeOf(o.created_at)}</TableCell>
                  <TableCell>{o.status === 'pending' && <div className="flex gap-1.5"><Button asChild size="xs" variant="outline"><Link to={`/pay/result?order=${o.order_no}`}>查看</Link></Button><Button size="xs" variant="outline" onClick={() => void cancel(o.order_no)}>取消</Button></div>}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
        <p className="mt-3 text-xs text-ink-3">退款、发票请通过微信服务号或发邮件到 business@dreamotech.cn 联系我们，并附上订单号。</p>
      </Panel>
    </section>
  )
}
