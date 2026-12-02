// 协议更新后请已登录用户重新确认（ZS-143）：/auth/me 的 terms_ok 为假时挡在所有登录后页面前面，同意后才能继续
import { useState } from 'react'
import { Link } from 'react-router'
import { BrandMark } from '@/components/shell/BrandMark'
import { Button } from '@/components/ui/button'
import { api, logout, reloadMe, useSession } from '@/lib/auth'

export function TermsGate() {
  const version = useSession((s) => s.user?.terms_version as string | undefined)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  async function agree() {
    setBusy(true); setErr('')
    const r = await api('POST', '/api/v1/auth/accept-terms', { version })
    if (r.ok) await reloadMe()
    else { setErr(r.data.detail || '没有成功，请刷新页面再试'); setBusy(false) }
  }
  return (
    <div className="grid min-h-dvh place-items-center bg-background p-4">
      <div className="w-full max-w-md rounded-lg border bg-card p-6 text-sm leading-relaxed">
        <BrandMark />
        <h1 className="mt-4 text-lg font-semibold">用户协议和隐私政策已更新</h1>
        <p className="mt-2">我们更新了<Link to="/terms" target="_blank" className="text-primary underline">《用户协议》</Link>和<Link to="/privacy" target="_blank" className="text-primary underline">《隐私政策》</Link>，主要是会员购买、退款和代金券。请看过后确认，同意后才能继续使用。</p>
        {err && <p className="mt-2 text-destructive">{err}</p>}
        <div className="mt-5 flex gap-2">
          <Button disabled={busy} onClick={() => void agree()}>同意并继续</Button>
          <Button variant="outline" disabled={busy} onClick={() => void logout()}>不同意，退出登录</Button>
        </div>
      </div>
    </div>
  )
}
