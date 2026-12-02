// 后台订单（ZS-140 第二部分）：筛选、详情、主动查单、退款（按未使用天数给建议值）、补开通、已开票标记
import { useState } from 'react'
import { Panel } from '@/components/shell/Panel'
import { Notice } from '@/components/shell/Notice'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { NativeSelect } from '@/components/ui/native-select'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { useAdminAct, useAdminQuery } from '@/lib/admin'
import { promptDialog } from '@/lib/dialogs'
import { cents, dateTimeOf, yuan } from '@/lib/format'
import { CHANNEL_LABEL, HELD_REASON, ORDER_STATUS, statusText } from '@/lib/pay'
import { cn } from '@/lib/utils'
import { QueryState } from './QueryState'

const REFUND_STATUS: Record<string, string> = { pending: '处理中', success: '成功', failed: '失败', queued: '排队中（等前一笔成功）' }
const GROUP_STATE: Record<string, string> = { done: '已完成', in_progress: '进行中', stopped: '已停止（前面那笔失败，后面的没有提交）', partial: '部分完成' }

function OrderDialog({ orderNo, onClose }: { orderNo: string; onClose: () => void }) {
  const act = useAdminAct()
  const q = useAdminQuery<any>(['order', orderNo], `/api/v1/admin/orders/${orderNo}`)
  const o = q.data
  const s = o?.refund_suggestion
  const [amount, setAmount] = useState('')
  const [days, setDays] = useState('')
  const [reason, setReason] = useState('')
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  // 幂等键：同一次打开对话框的重复点击只退一次；退款成功后换一个
  const [reqKey, setReqKey] = useState(() => crypto.randomUUID())
  const [withSrc, setWithSrc] = useState(false)          // 升级订单：同时从来源订单退回被折抵部分（ZS-143）
  const amt = withSrc && s ? yuan(s.amount_cents) : amount === '' && s ? yuan(s.amount_cents) : amount
  const dd = days === '' && s ? String(s.deduct_days) : days
  async function run(method: string, url: string, body?: unknown, ok?: string) {
    setBusy(true); const r = await act(method, url, body, ok); setBusy(false); await q.refetch(); return r
  }
  async function resolve(r: any, action: 'retry' | 'mark_failed') {
    if (action === 'retry') { await run('POST', `/api/v1/admin/refunds/${r.refund_no}/resolve`, { action }, '已用同一退款单号重新提交'); return }
    const v = await promptDialog({ title: `人工结束退款 ${r.refund_no}`, body: '只在确认渠道没有受理这笔退款时使用（例如已在商户后台查过）。结束后会员不动，可以重新发起退款。', confirmText: '标记失败',
      fields: [{ key: 'note', label: '依据', required: true }] })
    if (v) await run('POST', `/api/v1/admin/refunds/${r.refund_no}/resolve`, { action, note: v.note }, '已标记失败')
  }
  async function closeHeldZero() {
    const v = await promptDialog({ title: '关闭这笔零元订单', body: '没收钱、也开通不了的订单用这个关掉。代金券和折抵会还给用户，可以重新下单。', confirmText: '关闭',
      fields: [{ key: 'confirm', label: '输入「关闭」确认', required: true }] })
    if (v) await run('POST', `/api/v1/admin/orders/${orderNo}/close-held-zero`, { confirm: v.confirm }, '已关闭')
  }
  return (
    <Dialog open onOpenChange={(v) => { if (!v) onClose() }}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-xl">
        <DialogHeader><DialogTitle>订单 {orderNo}</DialogTitle><DialogDescription>金额以服务端套餐快照和渠道通知为准；浏览器跳转结果不作为依据。</DialogDescription></DialogHeader>
        {!o ? <p className="py-6 text-center text-ink-3">加载中…</p> : (
          <div className="grid gap-4 text-sm">
            <dl className="grid grid-cols-[6rem_1fr] gap-x-3 gap-y-1.5">
              <dt className="text-ink-3">用户</dt><dd>{o.username}</dd>
              <dt className="text-ink-3">套餐</dt><dd>{o.plan_name}（{o.days} 天）</dd>
              <dt className="text-ink-3">金额</dt><dd className="tnum">
                {(o.credit_cents > 0 || o.voucher_cents > 0) && <>标价 ¥{yuan(o.list_cents)} · </>}{o.credit_cents > 0 && <>升级折抵 −¥{yuan(o.credit_cents)} · </>}{o.voucher_cents > 0 && <>代金券 −¥{yuan(o.voucher_cents)} · </>}
                应付 ¥{yuan(o.amount_cents)}{o.paid_cents != null && <> · 实付 ¥{yuan(o.paid_cents)}</>}{o.refunded_cents > 0 && <> · 已退 ¥{yuan(o.refunded_cents)}</>}
                {o.credited_cents > 0 && <> · 已被折抵 ¥{yuan(o.credited_cents)}</>}</dd>
              {o.credits_used?.length > 0 && <><dt className="text-ink-3">折抵来源</dt><dd className="text-xs">{o.credits_used.map((c: any) => (
                <div key={c.id}>{c.source_no}：¥{yuan(c.cents)}（{c.days} 天，{({ pending: '锁定中', applied: '已生效', released: '已释放' } as Record<string, string>)[c.status] || c.status}{c.returned_cents > 0 && `，已退回 ¥${yuan(c.returned_cents)}`}）</div>))}</dd></>}
              {o.credited_to?.length > 0 && <><dt className="text-ink-3">被折抵</dt><dd className="text-xs">{o.credited_to.map((c: any) => (
                <div key={c.id}>被升级订单 {c.order_no} 折抵 ¥{yuan(c.cents)}（{c.status === 'pending' ? '待支付，锁定中' : '已生效，不能再退'}{c.returned_cents > 0 && `，已退回 ¥${yuan(c.returned_cents)}`}）</div>))}</dd></>}
              <dt className="text-ink-3">状态</dt><dd>{statusText(o)}{o.fulfillment === 'held' && <span className="ml-1 text-destructive">（{HELD_REASON[o.held_reason] || o.held_reason}）</span>}</dd>
              <dt className="text-ink-3">渠道</dt><dd>{CHANNEL_LABEL[o.channel] || o.channel}{o.channel_trade_no && <span className="ml-1 text-xs text-ink-3">{o.channel_trade_no}</span>}</dd>
              <dt className="text-ink-3">时间</dt><dd className="text-xs">下单 {dateTimeOf(o.created_at)}{o.paid_at && <> · 支付 {dateTimeOf(o.paid_at)}</>}</dd>
            </dl>
            <div className="flex flex-wrap gap-2">
              <Button size="sm" variant="outline" disabled={busy} onClick={() => void run('POST', `/api/v1/admin/orders/${orderNo}/sync`, undefined, '已向渠道查询')}>向渠道查询</Button>
              {o.fulfillment === 'held' && o.held_reason !== 'amount_mismatch' && !o.refunded_cents &&
                <Button size="sm" variant="outline" disabled={busy} onClick={() => void run('POST', `/api/v1/admin/orders/${orderNo}/fulfill`, undefined, '已补开通')}>核实后补开通</Button>}
              {o.fulfillment === 'held' && o.status === 'paid' && o.channel === 'none' && o.paid_cents === 0 && !o.refunds?.length &&
                <Button size="sm" variant="outline" disabled={busy} onClick={() => void closeHeldZero()}>关闭零元订单</Button>}
            </div>
            {o.attention === 'refund_overrun' && (
              <Notice tone="error">这笔订单出现多退：渠道先报失败、后来又确认成功，同一笔钱退了两次。请到商户后台核对，必要时联系用户追回或线下处理。</Notice>
            )}
            {o.attention === 'credit_overlap' && (
              <Notice tone="error">折抵来源订单的一笔退款在折抵之后才被渠道确认成功，超出部分已从折抵里冲回（记为已退回用户）。请核对这笔升级订单和来源订单的账。</Notice>
            )}
            {o.refund_groups?.some((g: any) => g.state === 'partial') && (
              <Notice tone="error">这笔订单有<b>部分完成</b>的退款组：前面的已成功（会员已扣回），后面的失败，用户少拿了钱。请对失败的那笔「重试」，或确认后人工结束并线下处理。</Notice>
            )}
            {s && !s.amount_unknown && o.fulfillment !== 'held' && !(s.amount_cents > 0 || s.source_cents > 0) && (
              <p className="rounded-md border px-3 py-2 text-sm text-ink-3">这笔订单现在没有可退的金额。</p>
            )}
            {s && (s.amount_unknown || o.fulfillment === 'held' || s.amount_cents > 0 || s.source_cents > 0) && (
              <form onSubmit={(e) => { e.preventDefault(); void run('POST', `/api/v1/admin/orders/${orderNo}/refund`, { amount_cents: cents(amt), deduct_days: Number(dd), reason: reason.trim(), request_key: reqKey, source_cents: withSrc ? s.source_cents : 0 }, '已提交退款').then((r) => { if (r.ok) { setReqKey(crypto.randomUUID()); setWithSrc(false) } }) }}
                className="grid gap-3 rounded-md border p-3">
                <div className="font-medium">原路退款</div>
                <Notice>
                  {s.amount_unknown ? '这笔订单的实付金额还没核实，请先点「向渠道查询」。'
                    : o.fulfillment === 'held'
                    ? '这笔订单没有开通过会员，建议全额退款、不扣天数。'
                    : <>这笔订单还剩 <b>{s.unused_days}</b> 天未使用；该用户当前会员链上共剩 <b>{s.chain_days}</b> 天（同等级先买的先用，之后的免费开通、邀请码排在后面）。
                      {!s.in_chain && ' 这笔订单的时长已不在当前会员里（如已升级或已到期），扣回天数只能为 0。'}</>}
                  {o.credit_cents > 0 && <div className="mt-1 text-xs">升级订单只能退还没用完的部分；到期后不能再做补偿性退款。</div>}
                  {o.credit_cents > 0
                    ? <div className="mt-1 text-xs">升级订单：总价值 ¥{yuan(s.value_cents)} =（实付 + 折抵）× 未使用天数 ÷ {o.days}，向上取整到分。现金部分 ¥{yuan(s.amount_cents)}（以实付为上限），超出的 ¥{yuan(s.source_cents)} 可以从来源订单原路退回。</div>
                    : <div className="mt-1 text-xs">建议退款 ¥{yuan(s.amount_cents)} = 实付 × 未使用天数 ÷ {o.days}，向上取整到分；可退上限 ¥{yuan(s.refundable_cents)}。</div>}
                </Notice>
                {s.source_cents > 0 && (
                  <div className="grid gap-1.5 rounded-md bg-secondary p-2.5 text-xs">
                    <label className="flex cursor-pointer items-center gap-2 text-sm"><Checkbox checked={withSrc} onCheckedChange={(c) => setWithSrc(!!c)} />同时从来源订单退回 ¥{yuan(s.source_cents)}（现金部分按上限退）</label>
                    {s.sources.map((x: any) => (
                      <div key={x.credit_id}>· {x.order_no}（{CHANNEL_LABEL[x.channel] || x.channel}）退回 ¥{yuan(x.cents)}
                        {x.old && <span className="ml-1 text-destructive">付款已超过 300 天，可能超出渠道退款期限，失败时转线下处理</span>}
                        {x.invoiced && <span className="ml-1 text-destructive">已开票，退回后需开红字发票</span>}</div>
                    ))}
                    <div className="text-ink-3">先提交本单现金那笔（带扣回天数），成功后才依次提交来源订单那几笔；任何一笔失败都只会少退。</div>
                  </div>
                )}
                <div className="grid grid-cols-2 gap-3">
                  <div className="grid gap-1.5"><Label htmlFor="rf-amt">退款金额（元）</Label><Input id="rf-amt" type="number" step="0.01" min="0" value={amt} disabled={withSrc} onChange={(e) => setAmount(e.target.value)} /></div>
                  <div className="grid gap-1.5"><Label htmlFor="rf-days">扣回会员天数</Label><Input id="rf-days" type="number" min="0" max={o.days} step="1" value={dd} onChange={(e) => setDays(e.target.value)} disabled={!s.in_chain} /></div>
                </div>
                <div className="grid gap-1.5"><Label htmlFor="rf-reason">退款原因（写入审计）</Label><Input id="rf-reason" value={reason} onChange={(e) => setReason(e.target.value)} maxLength={200} /></div>
                <div><Button type="submit" variant="destructive" size="sm" disabled={busy || !reason.trim() || !(cents(amt) > 0 || (withSrc && s.source_cents > 0))}>发起退款</Button></div>
              </form>
            )}
            {o.refund_groups?.length > 0 && (
              <div className="grid gap-1 text-xs">
                {o.refund_groups.map((g: any) => (
                  <div key={g.group_no} className={cn('rounded-md border px-2.5 py-1.5', g.state === 'partial' && 'border-destructive/50 bg-destructive/10')}>
                    退款组 {g.group_no}：{GROUP_STATE[g.state] || g.state}，已退 ¥{yuan(g.success_cents)} / 计划 ¥{yuan(g.planned_cents)}
                    <div className="text-ink-3">{g.rows.map((r: any) => `${r.order_no} ¥${yuan(r.amount_cents)} ${REFUND_STATUS[r.status] || r.status}`).join(' → ')}</div>
                  </div>
                ))}
              </div>
            )}
            {o.refunds?.length > 0 && (
              <Table>
                <TableHeader><TableRow>{['退款单', '金额', '扣回', '状态', '时间'].map((h) => <TableHead key={h}>{h}</TableHead>)}</TableRow></TableHeader>
                <TableBody>{o.refunds.map((r: any) => (
                  <TableRow key={r.refund_no}><TableCell className="text-xs">{r.refund_no}</TableCell><TableCell className="tnum">¥{yuan(r.amount_cents)}</TableCell>
                    <TableCell>{r.deduct_days} 天</TableCell><TableCell>{REFUND_STATUS[r.status] || r.status}{r.fail_reason && <div className="text-xs text-destructive">{r.fail_reason}</div>}</TableCell>
                    <TableCell className="text-xs">{dateTimeOf(r.created_at)}{r.status === 'pending' && <div className="mt-1 flex gap-1"><Button size="xs" variant="outline" disabled={busy} onClick={() => void resolve(r, 'retry')}>重新提交</Button><Button size="xs" variant="outline" disabled={busy} onClick={() => void resolve(r, 'mark_failed')}>人工结束</Button></div>}
                      {r.status === 'failed' && r.group_no && <div className="mt-1"><Button size="xs" variant="outline" disabled={busy} onClick={() => void resolve(r, 'retry')}>重试</Button></div>}
                      {r.status === 'queued' && <div className="mt-1"><Button size="xs" variant="outline" disabled={busy} onClick={() => void resolve(r, 'mark_failed')}>人工结束</Button></div>}</TableCell></TableRow>))}</TableBody>
              </Table>
            )}
            {['paid', 'partially_refunded', 'refunded'].includes(o.status) && o.paid_cents > 0 && (
              <div className="grid gap-2 rounded-md border p-3">
                <div className="font-medium">发票{o.invoiced_at && <span className="ml-2 text-xs font-normal text-ink-3">已开票 {dateTimeOf(o.invoiced_at)}{o.invoice_note && ` · ${o.invoice_note}`}</span>}</div>
                <div className="flex gap-2">
                  <Input value={note} onChange={(e) => setNote(e.target.value)} placeholder="发票号码、抬头等备注" aria-label="发票备注" className="flex-1" />
                  <Button size="sm" variant="outline" disabled={busy} onClick={() => void run('POST', `/api/v1/admin/orders/${orderNo}/invoice`, { invoiced: !o.invoiced_at, note: note || o.invoice_note || '' }, '已更新')}>{o.invoiced_at ? '取消已开票' : '标记已开票'}</Button>
                </div>
              </div>
            )}
          </div>
        )}
      </DialogContent>
    </Dialog>
  )
}

// 找不到订单、商户不符、验签失败、退款金额不符等通知：只能人工核对，放在这里看得到（审查 17）
function Anomalies() {
  const [show, setShow] = useState(false)
  const q = useAdminQuery<{ items: any[] }>(['payment-anomalies'], '/api/v1/admin/payment-anomalies', show)
  return (
    <div className="mt-6">
      <Button size="sm" variant="outline" onClick={() => setShow((v) => !v)}>{show ? '收起异常通知' : '查看异常通知'}</Button>
      {show && (
        <QueryState q={q}>
          <Table className="mt-3">
            <TableHeader><TableRow>{['时间', '渠道', '类型', '订单号', '验签', '结果'].map((h) => <TableHead key={h}>{h}</TableHead>)}</TableRow></TableHeader>
            <TableBody>
              {(q.data?.items || []).map((e) => (
                <TableRow key={e.id}><TableCell className="text-xs">{dateTimeOf(e.at)}</TableCell><TableCell>{CHANNEL_LABEL[e.channel] || e.channel}</TableCell>
                  <TableCell>{e.kind === 'refund' ? '退款' : '支付'}</TableCell><TableCell className="text-xs">{e.order_no || '—'}</TableCell>
                  <TableCell>{e.verified ? '通过' : '未通过'}</TableCell><TableCell className="text-xs">{e.outcome}</TableCell></TableRow>
              ))}
              {!q.data?.items?.length && <TableRow><TableCell colSpan={6} className="py-6 text-center text-ink-3">没有异常通知</TableCell></TableRow>}
            </TableBody>
          </Table>
        </QueryState>
      )}
    </div>
  )
}

export function OrdersTab() {
  const [status, setStatus] = useState('')
  const [username, setUsername] = useState('')
  const [held, setHeld] = useState(false)
  const [kind, setKind] = useState('')
  const [open, setOpen] = useState('')
  const qs = new URLSearchParams(Object.entries({ status, username: username.trim(), held: held ? 'true' : '', test: kind }).filter(([, v]) => v)).toString()
  const q = useAdminQuery<{ items: any[] }>(['orders', qs], `/api/v1/admin/orders${qs ? `?${qs}` : ''}`)
  const items = q.data?.items || []
  return (
    <Panel title={<>订单<small className="ml-2 text-xs font-normal text-ink-3">长期保存；红色为已收款未开通，需要人工处理</small></>}>
      <div className="mb-4 flex flex-wrap items-end gap-3">
        <div className="grid gap-1.5"><Label htmlFor="of-s">状态</Label>
          <NativeSelect id="of-s" value={status} onChange={(e) => setStatus(e.target.value)}><option value="">全部</option>{Object.entries(ORDER_STATUS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</NativeSelect></div>
        <div className="grid gap-1.5"><Label htmlFor="of-u">用户名</Label><Input id="of-u" value={username} onChange={(e) => setUsername(e.target.value)} className="w-40" /></div>
        <div className="grid gap-1.5"><Label htmlFor="of-k">类型</Label>
          <NativeSelect id="of-k" value={kind} onChange={(e) => setKind(e.target.value)}><option value="">全部</option><option value="false">正式订单</option><option value="true">门槛测试</option></NativeSelect></div>
        <label className="flex cursor-pointer items-center gap-2 pb-2 text-sm"><Checkbox checked={held} onCheckedChange={(c) => setHeld(!!c)} />只看已收款未开通</label>
      </div>
      <QueryState q={q}>
        <Table>
          <TableHeader><TableRow>{['订单号', '用户', '套餐', '金额', '渠道', '状态', '下单', '开票'].map((h) => <TableHead key={h}>{h}</TableHead>)}</TableRow></TableHeader>
          <TableBody>
            {items.map((o) => (
              <TableRow key={o.order_no} className={cn('cursor-pointer', (o.fulfillment === 'held' || o.attention) && 'bg-destructive/10')} onClick={() => setOpen(o.order_no)}>
                <TableCell className="text-xs"><span className="underline">{o.order_no}</span>{o.is_test ? <span className="ml-1.5 rounded bg-accent px-1.5 py-0.5 text-primary no-underline">门槛测试</span> : null}</TableCell><TableCell>{o.username}</TableCell><TableCell>{o.plan_name}</TableCell>
                <TableCell className="tnum">¥{yuan(o.amount_cents)}{o.refunded_cents > 0 && <div className="text-xs text-ink-3">已退 ¥{yuan(o.refunded_cents)}</div>}</TableCell>
                <TableCell>{CHANNEL_LABEL[o.channel] || o.channel}</TableCell>
                <TableCell className={cn(o.fulfillment === 'held' && 'text-destructive')}>{statusText(o)}{o.fulfillment === 'held' && <div className="text-xs">{HELD_REASON[o.held_reason] || o.held_reason}</div>}</TableCell>
                <TableCell className="text-xs">{dateTimeOf(o.created_at)}</TableCell><TableCell>{o.invoiced_at ? '已开' : '—'}</TableCell>
              </TableRow>
            ))}
            {!items.length && <TableRow><TableCell colSpan={8} className="py-8 text-center text-ink-3">没有订单</TableCell></TableRow>}
          </TableBody>
        </Table>
      </QueryState>
      {open && <OrderDialog orderNo={open} onClose={() => setOpen('')} />}
      <Anomalies />
    </Panel>
  )
}
