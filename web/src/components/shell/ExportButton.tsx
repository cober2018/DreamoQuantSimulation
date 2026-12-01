// 看板「导出 CSV」（ZS-141）：服务端按当前账号等级裁剪后生成文件，这里只负责下载。
// 有 data.export 权限才显示按钮；没有时显示「SVIP 可导出」，链到价格页
import { useState } from 'react'
import { Link } from 'react-router'
import { authedFetch, useCan } from '@/lib/auth'

export function ExportButton({ query }: { query: string }) {
  const can = useCan()
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState('')
  if (!can('data.export')) {
    return <Link to="/pricing" className="whitespace-nowrap text-xs text-ink-3 underline-offset-4 hover:text-foreground hover:underline">SVIP 可导出</Link>
  }
  async function run() {
    setBusy(true); setMsg('')
    try {
      const r = await authedFetch(`/api/v1/export/${query}`)
      if (!r.ok) {
        let detail = '导出失败，请稍后再试'
        try { detail = (await r.json()).detail || detail } catch { /* 非 JSON */ }
        setMsg(detail); return
      }
      const cd = r.headers.get('content-disposition') || ''
      const m = cd.match(/filename\*=UTF-8''([^;]+)/)
      const name = m ? decodeURIComponent(m[1]) : 'export.csv'
      const url = URL.createObjectURL(await r.blob())
      const a = document.createElement('a')
      a.href = url; a.download = name
      document.body.appendChild(a); a.click(); a.remove()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
    } finally {
      setBusy(false)
    }
  }
  return (
    <span className="inline-flex items-center gap-2">
      <button type="button" onClick={run} disabled={busy}
        className="whitespace-nowrap rounded-md border border-[var(--c-line-strong)] bg-card px-3 py-1.5 text-sm hover:bg-surface-hover disabled:opacity-60">
        {busy ? '导出中…' : '导出 CSV'}
      </button>
      {msg && <span role="alert" className="text-xs text-destructive">{msg}</span>}
    </span>
  )
}
