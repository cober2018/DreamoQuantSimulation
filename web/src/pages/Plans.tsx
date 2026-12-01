import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router'
import { useQuery } from '@tanstack/react-query'
import QRCode from 'qrcode'
import { PageHead } from '@/components/shell/PageHead'
import { Panel } from '@/components/shell/Panel'
import { Notice } from '@/components/shell/Notice'
import { Disclaimer } from '@/components/shell/Disclaimer'
import { BlurFade } from '@/components/fx/blur-fade'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { api, useSession } from '@/lib/auth'
import { dateOf, yuan } from '@/lib/format'
import { CHANNEL_LABEL, isMobile } from '@/lib/pay'
import { cn } from '@/lib/utils'

// 微信 Native：在浏览器本地把 code_url 画成二维码（不发给任何外部服务），轮询订单状态
function QrDialog({ order, onClose }: { order: { order_no: string; amount_cents: number; code_url: string }; onClose: () => void }) {
  const nav = useNavigate()
  const [img, setImg] = useState('')
  useEffect(() => { void QRCode.toDataURL(order.code_url, { width: 240, margin: 1 }).then(setImg) }, [order.code_url])
  useEffect(() => {
    const t = setInterval(async () => {
      const r = await api('GET', `/api/v1/orders/${order.order_no}`)
      if (r.ok && r.data.status !== 'pending') { clearInterval(t); nav(`/pay/result?order=${order.order_no}`) }
    }, 3000)
    return () => clearInterval(t)
  }, [order.order_no, nav])
  return (
    <Dialog open onOpenChange={(o) => { if (!o) onClose() }}>
      <DialogContent className="sm:max-w-sm">
        <DialogHeader><DialogTitle>微信扫码支付 ¥{yuan(order.amount_cents)}</DialogTitle><DialogDescription>请用微信扫一扫完成支付，二维码 15 分钟内有效。支付完成后页面会自动跳转。</DialogDescription></DialogHeader>
        <div className="grid place-items-center py-2">{img ? <img src={img} alt="微信支付二维码" width={240} height={240} /> : <div className="h-[240px] w-[240px] animate-pulse rounded bg-secondary" />}</div>
        <Button variant="outline" onClick={() => nav(`/pay/result?order=${order.order_no}`)}>我已支付</Button>
      </DialogContent>
    </Dialog>
  )
}

function useServiceWechat() {
  const q = useQuery({ queryKey: ['meta-site'], staleTime: Infinity, retry: false,
    queryFn: async () => { const r = await fetch('/api/v1/meta/site'); return r.ok ? r.json() : {} } })
  return (q.data?.service_wechat as string | undefined) || ''
}

export function Component() {
  const user = useSession((s) => s.user)
  const q = useQuery({ queryKey: ['plans'], queryFn: () => api('GET', '/api/v1/plans') })
  const chq = useQuery({ queryKey: ['pay-channels'], queryFn: () => api('GET', '/api/v1/pay/channels') })
  const service = useServiceWechat()
  const items: any[] = q.data?.ok ? q.data.data.items : []
  const contact: string = q.data?.ok ? q.data.data.contact_text : ''
  const channels: Record<string, string[]> = chq.data?.ok ? chq.data.data.items : {}
  const mobile = isMobile()
  // 电脑：支付宝跳转 + 微信扫码；手机浏览器：只有支付宝手机网站支付
  const options = Object.entries(channels).flatMap(([ch, scenes]) => {
    const scene = mobile ? (scenes.includes('wap') ? 'wap' : '') : (scenes.includes('pc') ? 'pc' : scenes.includes('native') ? 'native' : '')
    return scene ? [{ ch, scene }] : []
  })
  const [busy, setBusy] = useState('')
  const [err, setErr] = useState('')
  const [qr, setQr] = useState<any>(null)
  const once = useRef(false)
  async function buy(plan: any, ch: string, scene: string) {
    if (once.current) return
    once.current = true; setBusy(`${plan.id}:${ch}`); setErr('')
    const r = await api('POST', '/api/v1/orders', { plan_id: plan.id, channel: ch, scene })
    once.current = false; setBusy('')
    if (!r.ok) { setErr(r.data.detail || '下单失败，请稍后再试'); return }
    if (r.data.pay.type === 'redirect') window.location.assign(r.data.pay.url)
    else setQr({ order_no: r.data.order_no, amount_cents: r.data.amount_cents, code_url: r.data.pay.code_url })
  }
  const error = q.data && !q.data.ok ? q.data.data.detail || '套餐信息暂时无法加载' : q.isError ? '套餐信息暂时无法加载' : ''
  return (
    <section>
      <PageHead title="会员套餐" sub={<>当前等级：{user?.role_label}{user?.member_expires_at ? `，到期 ${dateOf(user.member_expires_at)}` : ''} · <Link className="underline" to="/orders">我的订单</Link></>} />
      {q.isPending ? <div className="py-16 text-center text-ink-3">加载中…</div>
        : error ? (
          <div className="mb-4 flex flex-wrap items-center gap-3 rounded-md border border-destructive/40 bg-destructive/10 px-4 py-3 text-sm">
            <span>{error}</span><Button size="sm" variant="outline" onClick={() => q.refetch()}>重试</Button>
          </div>
        ) : (
          <>
            {user?.payment_test && <Notice tone="warn" className="mb-3">门槛测试模式：你的账号在测试名单里，可以购买标有「门槛测试」的套餐（付费开关关闭时只有这些）；产生的订单在后台标为测试订单。</Notice>}
            {err && <Notice tone="error" className="mb-3">{err}</Notice>}
            {!items.length && <div className="py-10 text-center text-ink-3">暂未开放购买，如需开通请联系管理员。</div>}
            <div className="mb-4 grid gap-3" style={{ gridTemplateColumns: 'repeat(auto-fill, minmax(220px, 1fr))' }}>
              {items.map((p, i) => {
                const current = p.role === user?.role
                return (
                  <BlurFade key={p.id} delay={Math.min(i * 0.06, 0.4)}>
                    <div className={cn('flex h-full flex-col rounded-lg border bg-card p-5 shadow-[var(--shadow-1)]', current && 'border-primary')}>
                      <div className="flex items-center justify-between text-xs text-ink-3"><span>{p.role_label}{p.test_only && <span className="ml-1.5 rounded bg-accent px-1.5 py-0.5 text-primary">门槛测试</span>}</span>{current && <span className="rounded-full bg-accent px-2 py-0.5 text-primary">当前等级</span>}</div>
                      <h2 className="mt-1 text-[17px] font-medium">{p.name}</h2>
                      <div className="mt-3 flex items-baseline gap-1">
                        <span className="num-display text-[26px] text-primary">¥{yuan(p.price_cents)}</span>
                        <span className="text-xs text-ink-3">/ {p.duration_days} 天</span>
                      </div>
                      {p.note && <p className="mt-2 text-xs leading-relaxed text-ink-3">{p.note}</p>}
                      {options.length > 0 && (
                        <div className="mt-auto flex flex-wrap gap-2 pt-4">
                          {options.map(({ ch, scene }) => (
                            <Button key={ch} size="sm" variant={ch === options[0].ch ? 'default' : 'outline'} disabled={!!busy}
                              onClick={() => void buy(p, ch, scene)}>{busy === `${p.id}:${ch}` ? '正在下单…' : CHANNEL_LABEL[ch] || ch}</Button>
                          ))}
                        </div>
                      )}
                    </div>
                  </BlurFade>
                )
              })}
            </div>
            <Panel title="说明">
              {options.length > 0
                ? <p className="text-sm leading-relaxed">支付成功后自动开通，无需重新登录。同等级续期从原到期日顺延；升级从支付成功时起算，<strong>原来较低等级的剩余时长会作废</strong>。退款按未使用天数比例原路退回，详见<Link className="text-primary underline" to="/terms">用户协议</Link>。{mobile && channels.wechat ? '微信支付请在电脑上扫码。' : ''}</p>
                : <p className="whitespace-pre-wrap text-sm">{contact || '请联系管理员开通。'}</p>}
              <p className="mt-3 text-xs leading-relaxed text-ink-3">退款、发票或订单问题：{service ? <>微信服务号「{service}」或</> : null}发邮件到 business@dreamotech.cn。也可在“我的账号”使用邀请码。</p>
            </Panel>
          </>
        )}
      {qr && <QrDialog order={qr} onClose={() => setQr(null)} />}
      <Disclaimer />
    </section>
  )
}
