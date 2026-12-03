// 邮箱找回密码（ZS-140）。已绑定邮箱的账号自助重置；没绑邮箱的保留人工方式
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router'
import { BrandMark } from '@/components/shell/BrandMark'
import { ThemeToggle } from '@/components/shell/ThemeToggle'
import { PasswordInput } from '@/components/shell/PasswordInput'
import { BlurFade } from '@/components/fx/blur-fade'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { PASSWORD_RULE } from '@/lib/auth'

const MANUAL = '忘记密码请发邮件到 business@dreamotech.cn，我们核实后为你重置。'

async function post(url: string, body: unknown) {
  const r = await fetch(url, { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
  let data: any = {}
  try { data = await r.json() } catch { /* 空体 */ }
  return { ok: r.ok, status: r.status, data }
}

export function Component() {
  const nav = useNavigate()
  const [email, setEmail] = useState('')
  const [code, setCode] = useState('')
  const [pw, setPw] = useState('')
  const [sent, setSent] = useState(false)
  const [noMail, setNoMail] = useState(false)
  const [cooldown, setCooldown] = useState(0)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const timer = useRef<ReturnType<typeof setInterval> | undefined>(undefined)
  useEffect(() => () => clearInterval(timer.current), [])

  async function sendCode() {
    setError(''); setBusy(true)
    const r = await post('/api/v1/auth/password/forgot', { email: email.trim() })
    setBusy(false)
    if (r.status === 404) { setNoMail(true); return }
    if (!r.ok) { setError(r.data.detail || '发送失败，请稍后再试'); return }
    setSent(true); setCooldown(60)
    clearInterval(timer.current)
    timer.current = setInterval(() => setCooldown((c) => { if (c <= 1) clearInterval(timer.current); return Math.max(0, c - 1) }), 1000)
  }

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (!sent) { await sendCode(); return }
    setError(''); setBusy(true)
    const r = await post('/api/v1/auth/password/reset', { email: email.trim(), code: code.trim(), new_password: pw })
    setBusy(false)
    if (!r.ok) { setError(r.data.detail || '重置失败'); return }
    nav('/login?reset=1', { replace: true })
  }

  return (
    <div className="dot-field grid min-h-screen place-items-center bg-background px-4 py-10">
      <ThemeToggle className="!fixed right-4 top-4 !z-10 bg-card" />
      <BlurFade className="w-full max-w-[400px]" duration={0.5}>
        <div className="mb-6 flex items-center justify-center gap-2.5">
          <BrandMark size={34} />
          <span className="text-2xl" style={{ fontFamily: 'var(--font-display)' }}>知数星耀</span>
        </div>
        <div className="rounded-xl border bg-card p-6 shadow-[var(--shadow-2)] sm:p-8">
          <h1 className="text-[26px] font-normal leading-tight" style={{ fontFamily: 'var(--font-display)' }}>找回密码</h1>
          {noMail ? (
            <p className="mt-4 text-sm leading-relaxed text-ink-2">{MANUAL}</p>
          ) : (
            <form onSubmit={submit} className="mt-6 grid gap-4">
              <p className="text-xs leading-relaxed text-ink-3">输入账号绑定的邮箱，我们会发送验证码。没有绑定邮箱的账号：{MANUAL}登录后可在「我的账号」绑定邮箱，以后就能自助找回。</p>
              <div className="grid gap-1.5">
                <Label htmlFor="fp-email">绑定的邮箱</Label>
                <div className="flex gap-2">
                  <Input id="fp-email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="email" required className="flex-1" />
                  {sent && <Button type="button" variant="outline" disabled={cooldown > 0 || busy} onClick={sendCode}>{cooldown > 0 ? `${cooldown} 秒后重发` : '重新发送'}</Button>}
                </div>
              </div>
              {sent && (
                <>
                  <p className="text-xs leading-relaxed text-ink-3">如果这个邮箱绑定了账号，验证码已经发出，10 分钟内有效。没收到请检查垃圾邮件。</p>
                  <div className="grid gap-1.5">
                    <Label htmlFor="fp-code">邮箱验证码</Label>
                    <Input id="fp-code" value={code} onChange={(e) => setCode(e.target.value)} inputMode="numeric" maxLength={6} required className="tnum" />
                  </div>
                  <PasswordInput label="新密码" value={pw} onChange={(e) => setPw(e.target.value)} placeholder={PASSWORD_RULE} autoComplete="new-password" />
                </>
              )}
              {error && <p role="alert" className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm">{error}</p>}
              <Button type="submit" size="lg" disabled={busy || !email.trim() || (sent && (!code.trim() || !pw))} className="mt-1 w-full">{sent ? '重置密码' : '发送验证码'}</Button>
            </form>
          )}
        </div>
        <p className="mt-6 text-center text-xs text-ink-3"><Link to="/login" className="hover:text-foreground">返回登录</Link></p>
      </BlurFade>
    </div>
  )
}
