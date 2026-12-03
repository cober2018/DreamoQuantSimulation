import { useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { PageHead } from '@/components/shell/PageHead'
import { RecordLine } from '@/components/shell/RecordLine'
import { Panel } from '@/components/shell/Panel'
import { Notice } from '@/components/shell/Notice'
import { PasswordInput } from '@/components/shell/PasswordInput'
import { BlurFade } from '@/components/fx/blur-fade'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { api, logout, PASSWORD_RULE, payOn, reloadMe, trialText, useSession } from '@/lib/auth'
import { confirmDialog } from '@/lib/dialogs'
import { cn } from '@/lib/utils'
import { daysLeft, dateOf, yuan } from '@/lib/format'

const STATUS: Record<string, string> = { active: '有效', revoked: '已吊销', expired: '已过期', invalidated: '改密后失效' }
const selectCls = 'h-9 rounded-md border border-input bg-transparent px-3 text-sm shadow-xs outline-none focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50'

function copy(text: string) {
  navigator.clipboard?.writeText(text).then(() => toast.success('已复制'), () => toast.error('复制失败，请手动选中复制'))
}

function PasswordPanel() {
  const nav = useNavigate()
  const [oldPw, setOldPw] = useState('')
  const [newPw, setNewPw] = useState('')
  const [msg, setMsg] = useState('')
  const [busy, setBusy] = useState(false)
  async function submit(e: FormEvent) {
    e.preventDefault()
    setMsg(''); setBusy(true)
    const r = await api('POST', '/api/v1/auth/change-password', { old_password: oldPw, new_password: newPw })
    setBusy(false)
    if (!r.ok) { setMsg(r.data.detail || '修改失败'); return }
    await logout()
    nav('/login', { replace: true })
  }
  return (
    <Panel title="修改密码">
      <form onSubmit={submit} className="grid max-w-[420px] gap-3">
        <PasswordInput label="原密码" value={oldPw} onChange={(e) => setOldPw(e.target.value)} placeholder="原密码" autoComplete="current-password" />
        <PasswordInput label="新密码" value={newPw} onChange={(e) => setNewPw(e.target.value)} placeholder={`新密码（${PASSWORD_RULE}）`} autoComplete="new-password" />
        <div><Button type="submit" disabled={!oldPw || !newPw || busy}>修改并重新登录</Button></div>
      </form>
      {msg && <Notice tone="error" className="mt-3">{msg}</Notice>}
    </Panel>
  )
}

function RedeemPanel() {
  const [code, setCode] = useState('')
  const [res, setRes] = useState<{ ok: boolean; text: string } | null>(null)
  async function submit(e: FormEvent) {
    e.preventDefault()
    const r = await api('POST', '/api/v1/invite/redeem', { code })
    setRes({ ok: r.ok, text: r.ok ? `兑换成功：${r.data.role_label}，到期 ${dateOf(r.data.member_expires_at)}` : r.data.detail || '兑换失败' })
    if (r.ok) { setCode(''); await reloadMe() }
  }
  return (
    <Panel title="邀请码兑换">
      <p className="mb-3 text-sm text-ink-3">已获得邀请码可在此兑换{payOn() ? <>；付费开通请查看<Link className="text-primary underline" to="/plans">会员套餐</Link></> : null}。</p>
      <form onSubmit={submit} className="flex max-w-[420px] gap-2">
        <Input value={code} onChange={(e) => setCode(e.target.value.trim())} placeholder="XXXX-XXXX-XXXX" aria-label="邀请码" />
        <Button type="submit" variant="outline" disabled={!code}>兑换</Button>
      </form>
      {res && <Notice tone={res.ok ? 'info' : 'error'} className="mt-3">{res.text}</Notice>}
    </Panel>
  )
}

// 我的代金券（ZS-143 二期）：列出券和状态；兑换码领券。付费开关关着时面板照常显示，但兑换框换成提示（ZS-149：开关关时不发券）
const VSTATUS: Record<string, string> = { unused: '未使用', locked: '待支付订单占用', used: '已使用', expired: '已过期' }
function VoucherPanel() {
  const open = useSession((s) => !!s.user?.payment_enabled && !s.user?.payment_test)
  const q = useQuery({ queryKey: ['my-vouchers'], queryFn: () => api('GET', '/api/v1/vouchers') })
  const qc = useQueryClient()
  const [code, setCode] = useState('')
  const [res, setRes] = useState<{ ok: boolean; text: string } | null>(null)
  const items: any[] = q.data?.ok ? q.data.data.items : []
  async function submit(e: FormEvent) {
    e.preventDefault()
    const r = await api('POST', '/api/v1/vouchers/redeem', { code })
    setRes({ ok: r.ok, text: r.ok ? `领到：${r.data.name} ¥${yuan(r.data.face_cents)}` : r.data.detail || '兑换失败' })
    if (r.ok) { setCode(''); await qc.invalidateQueries({ queryKey: ['my-vouchers'] }) }
  }
  return (
    <Panel title="我的代金券">
      {items.length ? (
        <ul className="mb-3 grid gap-1.5 text-sm">
          {items.map((v) => (
            <li key={v.id} className="flex flex-wrap items-baseline justify-between gap-2 rounded-md border px-3 py-2">
              <span>{v.name} <b className="tnum">¥{yuan(v.face_cents)}</b>{v.min_cents > 0 && <span className="ml-1 text-xs text-ink-3">满 ¥{yuan(v.min_cents)} 可用</span>}</span>
              <span className="text-xs text-ink-3">{VSTATUS[v.status] || v.status}{v.expires_at && v.status === 'unused' && `，${dateOf(v.expires_at)} 前有效`}</span>
            </li>
          ))}
        </ul>
      ) : <p className="mb-3 text-sm text-ink-3">还没有代金券。</p>}
      {open ? (
        <form onSubmit={submit} className="flex max-w-[420px] gap-2">
          <Input value={code} onChange={(e) => setCode(e.target.value.trim())} placeholder="代金券兑换码" aria-label="代金券兑换码" />
          <Button type="submit" variant="outline" disabled={!code}>领取</Button>
        </form>
      ) : <p className="text-sm text-ink-3">会员购买开放后才能兑换代金券。</p>}
      {res && <Notice tone={res.ok ? 'info' : 'error'} className="mt-3">{res.text}</Notice>}
      <p className="mt-2 text-xs text-ink-3">代金券不能买、不能转让、不能换现金；一单只能用一张，退款时不退券（付款后还没开通就全额退款的，券退回）。</p>
    </Panel>
  )
}

function EmailPanel() {
  const user = useSession((s) => s.user)!
  const [email, setEmail] = useState('')
  const [code, setCode] = useState('')
  const [pw, setPw] = useState('')
  const [sent, setSent] = useState(false)
  const [res, setRes] = useState<{ ok: boolean; text: string } | null>(null)
  const [busy, setBusy] = useState(false)
  if (!user.mail_available) return null
  async function send() {
    setRes(null); setBusy(true)
    const r = await api('POST', '/api/v1/account/email/code', { email: email.trim() })
    setBusy(false)
    if (!r.ok) { setRes({ ok: false, text: r.data.detail || '发送失败' }); return }
    setSent(true); setRes({ ok: true, text: '验证码已发到新邮箱，10 分钟内有效。' })
  }
  async function bind(e: FormEvent) {
    e.preventDefault()
    setRes(null); setBusy(true)
    const r = await api('POST', '/api/v1/account/email', { email: email.trim(), code: code.trim(), password: pw })
    setBusy(false)
    if (!r.ok) { setRes({ ok: false, text: r.data.detail || '绑定失败' }); return }
    setRes({ ok: true, text: `已绑定 ${r.data.email}` }); setEmail(''); setCode(''); setPw(''); setSent(false)
    await reloadMe()
  }
  return (
    <Panel title="邮箱">
      <p className="mb-3 text-sm text-ink-3">{user.email_bound ? <>当前绑定：<span className="font-medium text-foreground">{String(user.email)}</span>。忘记密码时可用它自助重置。</> : '还没有绑定邮箱。绑定后，忘记密码时可以在登录页自助重置。'}</p>
      <form onSubmit={bind} className="grid max-w-[420px] gap-3">
        <div className="flex gap-2">
          <Input type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder={user.email_bound ? '新邮箱' : '邮箱'} aria-label="邮箱" autoComplete="email" className="flex-1" />
          <Button type="button" variant="outline" disabled={!email.trim() || busy} onClick={send}>{sent ? '重新发送' : '获取验证码'}</Button>
        </div>
        {sent && (
          <>
            <Input value={code} onChange={(e) => setCode(e.target.value)} inputMode="numeric" maxLength={6} placeholder="邮箱验证码" aria-label="邮箱验证码" className="tnum" />
            <PasswordInput label="当前密码" value={pw} onChange={(e) => setPw(e.target.value)} placeholder="当前密码" autoComplete="current-password" />
            <div><Button type="submit" disabled={!code.trim() || !pw || busy}>{user.email_bound ? '更换邮箱' : '绑定邮箱'}</Button></div>
          </>
        )}
      </form>
      {res && <Notice tone={res.ok ? 'info' : 'error'} className="mt-3">{res.text}</Notice>}
    </Panel>
  )
}

function DeletePanel() {
  const nav = useNavigate()
  const user = useSession((s) => s.user)!
  const [pw, setPw] = useState('')
  const [word, setWord] = useState('')
  const [msg, setMsg] = useState('')
  const [busy, setBusy] = useState(false)
  // 已支付且未退完的订单：确认页明确提示剩余会员作废、不退款（与付费开关无关）
  const paid = useQuery({ queryKey: ['paid-orders'], queryFn: () => api('GET', '/api/v1/account/paid-orders') })
  const paidCount: number = paid.data?.ok ? paid.data.data.count : 0
  if (user.role === 'admin') {
    return <Panel title="注销账号"><p className="text-sm text-ink-3">管理员账号不能自助注销，请先由其他管理员取消你的管理员角色。</p></Panel>
  }
  async function submit(e: FormEvent) {
    e.preventDefault()
    if (!(await confirmDialog({ title: '确定注销账号？', body: `${paidCount ? `你有 ${paidCount} 笔已付费订单，` : ''}注销立即生效，不可恢复。剩余会员时长随之作废，注销后不予退款${paidCount ? '；如需退款请先联系客服' : ''}。`, confirmText: '注销', danger: true }))) return
    setMsg(''); setBusy(true)
    const r = await api('POST', '/api/v1/account/delete', { password: pw, confirm: word.trim() })
    setBusy(false)
    if (!r.ok) { setMsg(r.data.detail || '注销失败'); return }
    await logout()
    nav('/login', { replace: true })
  }
  return (
    <Panel title="注销账号">
      <ul className="mb-3 list-disc space-y-1 pl-5 text-sm text-ink-3">
        <li>注销立即生效，不可恢复；账号无法再登录，所有设备的登录和大模型客户端令牌都会失效。</li>
        <li>剩余会员时长随之作废，不予退款。{paidCount > 0 && <strong>你有 {paidCount} 笔已付费订单，如需退款请先通过微信服务号或邮件 business@dreamotech.cn 联系客服，再注销。</strong>}</li>
        <li>我们会删除你的用户名、邮箱、微信绑定和匿名编号的对应关系；开通记录因记账需要保留，但不再对应到你。</li>
      </ul>
      <form onSubmit={submit} className="grid max-w-[420px] gap-3">
        <PasswordInput label="当前密码" value={pw} onChange={(e) => setPw(e.target.value)} placeholder="当前密码" autoComplete="current-password" />
        <Input value={word} onChange={(e) => setWord(e.target.value)} placeholder="输入「注销」两个字确认" aria-label="输入注销确认" />
        <div><Button type="submit" variant="destructive" disabled={!pw || word.trim() !== '注销' || busy}>注销账号</Button></div>
      </form>
      {msg && <Notice tone="error" className="mt-3">{msg}</Notice>}
    </Panel>
  )
}

// 接口 404（未开启）或 403（不在名单）时整块不显示
function McpPanel({ data }: { data: any }) {
  const qc = useQueryClient()
  const [name, setName] = useState('')
  const [days, setDays] = useState('90')
  const [msg, setMsg] = useState('')
  // 新令牌只放在内存里，离开页面就没有了
  const [token, setToken] = useState('')
  const endpoint = `${location.origin}${data.endpoint_path || '/mcp'}`
  const snippet = JSON.stringify({ mcpServers: { 'zhishu-xingyao': { type: 'http', url: endpoint, headers: { Authorization: `Bearer ${token || '<你的令牌>'}` } } } }, null, 2)
  const create = useMutation({
    mutationFn: () => api('POST', '/api/v1/account/mcp-tokens', { name, expires_days: days === 'forever' ? null : Number(days) }),
    onSuccess: (r) => {
      if (!r.ok) { setMsg(r.data.detail || '生成失败'); return }
      setMsg(''); setToken(r.data.token); setName('')
      void qc.invalidateQueries({ queryKey: ['mcp-tokens'] })
    },
  })
  const revoke = useMutation({
    mutationFn: (id: number) => api('POST', `/api/v1/account/mcp-tokens/${id}/revoke`),
    onSuccess: (r) => { if (!r.ok) { setMsg(r.data.detail || '吊销失败'); return } setMsg(''); void qc.invalidateQueries({ queryKey: ['mcp-tokens'] }) },
  })
  async function onRevoke(t: any) {
    if (await confirmDialog({ title: `吊销令牌 ${t.prefix}…？`, body: '使用它的客户端将立即无法读取数据。', confirmText: '吊销', danger: true })) revoke.mutate(t.id)
  }
  return (
    <Panel title="大模型客户端接入（内测）">
      <p className="mb-3 text-sm leading-relaxed text-ink-3">在支持的大模型客户端里只读调用本平台数据，等级与网页一致。当前限额：每分钟 {data.limits?.per_minute} 次、24 小时 {data.limits?.per_day} 次；每人最多 {data.max_active} 把有效令牌。</p>
      <div className="mb-3 flex flex-wrap items-center gap-2 text-sm">
        <span>服务地址：</span><code className="rounded bg-secondary px-1.5 py-0.5 text-[13px]">{endpoint}</code>
        <Button type="button" size="xs" variant="outline" onClick={() => copy(endpoint)}>复制</Button>
      </div>
      <form onSubmit={(e) => { e.preventDefault(); create.mutate() }} className="flex flex-wrap gap-2">
        <Input value={name} onChange={(e) => setName(e.target.value)} maxLength={32} placeholder="备注（如 Claude Desktop）" aria-label="令牌备注" className="w-56" />
        <select value={days} onChange={(e) => setDays(e.target.value)} aria-label="有效期" className={selectCls}>
          <option value="30">30 天有效</option><option value="90">90 天有效</option><option value="180">180 天有效</option><option value="forever">长期有效</option>
        </select>
        <Button type="submit" disabled={create.isPending}>生成令牌</Button>
      </form>
      {msg && <Notice tone="error" className="mt-3">{msg}</Notice>}
      {token && (
        <Notice className="mt-3">
          <div>新令牌只显示这一次，请立即复制保存：</div>
          <code className="my-1.5 block break-all rounded bg-background px-2 py-1.5 font-mono text-[13px]">{token}</code>
          <Button type="button" size="xs" variant="outline" onClick={() => copy(token)}>复制</Button>
        </Notice>
      )}
      <div className="mb-1.5 mt-5 text-xs text-ink-3">客户端配置（把令牌填进 Authorization）</div>
      <pre className="max-h-56 overflow-auto rounded-md bg-secondary p-3 text-xs">{snippet}</pre>
      <Button type="button" size="xs" variant="outline" className="mt-2" onClick={() => copy(snippet)}>复制配置</Button>
      {data.items?.length > 0 && (
        <div className="mt-5">
          <Table>
            <TableHeader><TableRow>{['令牌', '备注', '创建', '到期', '最近使用', '状态', ''].map((h, i) => <TableHead key={i}>{h}</TableHead>)}</TableRow></TableHeader>
            <TableBody>
              {data.items.map((t: any) => (
                <TableRow key={t.id}>
                  <TableCell><code>{t.prefix}…</code></TableCell><TableCell>{t.name || '-'}</TableCell>
                  <TableCell className="tnum">{dateOf(t.created_at)}</TableCell>
                  <TableCell className="tnum">{t.expires_at ? dateOf(t.expires_at) : '长期'}</TableCell>
                  <TableCell className="tnum">{t.last_used_at ? dateOf(t.last_used_at) : '-'}</TableCell>
                  <TableCell><Badge variant={t.status === 'active' ? 'secondary' : 'outline'} className={cn(t.status !== 'active' && 'text-ink-3')}>{STATUS[t.status] || t.status}</Badge></TableCell>
                  <TableCell>{t.status === 'active' && <Button size="xs" variant="outline" onClick={() => onRevoke(t)}>吊销</Button>}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}
    </Panel>
  )
}

export function Component() {
  const nav = useNavigate()
  const user = useSession((s) => s.user)!
  const left = daysLeft(user.member_expires_at)
  const mcp = useQuery({ queryKey: ['mcp-tokens'], queryFn: () => api('GET', '/api/v1/account/mcp-tokens') })
  const mcpData = mcp.data?.ok ? mcp.data.data : null
  // MCP 打开但当前等级没有权限（403）：提示需要 SVIP；总开关关着时接口 404，不提示
  const mcpNeedsSvip = mcp.data?.status === 403
  async function out() { await logout(); nav('/login', { replace: true }) }
  const [outAllMsg, setOutAllMsg] = useState('')
  async function outAll() {
    if (!(await confirmDialog({ title: '退出所有设备？', body: '本账号在所有网页、小程序上的登录都会失效，已生成的大模型客户端令牌也会失效。之后需要重新登录。', confirmText: '全部退出', danger: true }))) return
    const r = await api('POST', '/api/v1/auth/logout-all')
    if (!r.ok) { setOutAllMsg(r.data.detail || '操作失败，请稍后再试'); return }
    await logout()
    nav('/login', { replace: true })
  }
  const trial = trialText(user)
  return (
    <section>
      <PageHead title="我的账号" />
      <div className={cn('grid grid-cols-1 gap-4', mcpData && 'xl:grid-cols-12')}>
        <div className={cn('grid content-start gap-4', mcpData ? 'xl:col-span-5' : 'max-w-[720px]')}>
          <BlurFade>
            <Panel title="账号信息">
              <dl className="divide-y rounded-md border bg-background/50 text-sm">
                {[
                  ['用户名', user.username, undefined],
                  ['当前等级', user.role_label, user.member_expires_at ? `到期 ${dateOf(user.member_expires_at)}（剩 ${left} 天）` : undefined],
                  ['可查看历史', `${user.history_days} 个交易日`, undefined],
                ].map(([k, v, sub]) => (
                  <div key={k as string} className="flex items-baseline justify-between gap-4 px-3.5 py-2.5">
                    <dt className="shrink-0 text-ink-3">{k}</dt>
                    <dd className="min-w-0 text-right"><span className="break-all font-medium">{v}</span>{sub && <div className="tnum text-xs text-ink-3">{sub}</div>}</dd>
                  </div>
                ))}
              </dl>
              <div className="mt-3 grid gap-2">
                {user.must_change_password && <Notice>请先修改初始/临时密码，否则无法访问数据页面。</Notice>}
                {trial && <Notice>{trial}</Notice>}
                {left !== null && left <= 7 && <Notice tone="warn">会员将于 {left} 天后到期{payOn() && '，续期请查看会员套餐'}。</Notice>}
              </div>
              {payOn() && <div className="mt-4 flex flex-wrap gap-2"><Button asChild><Link to="/plans">{user.member_expires_at ? '续期 / 升级' : '开通会员'}</Link></Button><Button asChild variant="outline"><Link to="/orders">我的订单</Link></Button></div>}
            </Panel>
          </BlurFade>
          <BlurFade delay={0.06}><PasswordPanel /></BlurFade>
          <BlurFade delay={0.09}><EmailPanel /></BlurFade>
          <BlurFade delay={0.12}><RedeemPanel /></BlurFade>
          <BlurFade delay={0.14}><VoucherPanel /></BlurFade>
          <BlurFade delay={0.18}>
            <Panel>
              <div className="flex flex-wrap gap-2">
                <Button variant="outline" onClick={out}>退出登录</Button>
                <Button variant="outline" onClick={outAll}>退出所有设备</Button>
              </div>
              <p className="mt-2 text-xs leading-relaxed text-ink-3">「退出所有设备」会让本账号在所有网页、小程序上的登录失效，已生成的大模型客户端令牌也会一起失效，客户端需要换新令牌才能继续读取数据。</p>
              {outAllMsg && <Notice tone="error" className="mt-3">{outAllMsg}</Notice>}
            </Panel>
          </BlurFade>
          {mcpNeedsSvip && (
            <p className="rounded-md border bg-card px-4 py-3 text-sm text-ink-2">
              MCP 数据服务需要 SVIP。<Link to="/pricing" className="text-primary underline-offset-4 hover:underline">查看会员与价格</Link>
            </p>
          )}
          <BlurFade delay={0.2}><DeletePanel /></BlurFade>
        </div>
        {mcpData && <div className="xl:col-span-7"><BlurFade delay={0.1}><McpPanel data={mcpData} /></BlurFade></div>}
      </div>
      {/* 账号页只挂备案号，不放投资免责声明 */}
      <footer className="mt-8 text-xs leading-relaxed text-ink-3"><RecordLine /></footer>
    </section>
  )
}
