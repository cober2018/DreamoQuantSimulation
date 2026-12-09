// 复盘工作台（ZS-172）：按节点选择 → 取今日数据 → 生成提示词 → 复制到用户自己的大模型里用。
// 红线（不出买卖建议）由 review/prompt.ts 写死拼进提示词，这个页面只展示，没有开关。
import { useMemo, useState } from 'react'
import { Check, Copy, Lock } from 'lucide-react'
import { toast } from 'sonner'
import { PageHead } from '@/components/shell/PageHead'
import { Panel } from '@/components/shell/Panel'
import { Disclaimer } from '@/components/shell/Disclaimer'
import { useCan, useSession } from '@/lib/auth'
import { cn } from '@/lib/utils'
import { BLOCKS, blockById, requestCount } from '@/review/blocks'
import { takeSnapshot } from '@/review/snapshot'
import {
  buildPrompt, CLOSING_LINE, defaultBlocks, estimate, FIXED_CONSTRAINTS, LABELS, selectedMethods,
  type BlockSnap, type Choice, type Pack,
} from '@/review/prompt'
import packJson from '@/review/pack.v1.json'
// 方法论包 v1 里第 3 个方法论改写自 Apache-2.0 授权的材料，许可声明要在页面上看得到
import notice from '@/review/NOTICE.v1.md?raw'

const pack = packJson as unknown as Pack
// 生成提示词要的权限：先按 VIP 及以上（有参与度页）判断。12-31 以后的规则等用户定（ZS-172 P0 第四节）
const GENERATE_PERM = 'page.participation'
// SVIP 的 MCP 还没在生产打开（ZS-162）。打开以后改成 true，并且只给有 client.mcp 的账号
const MCP_READY = false

function Chip({ on, disabled, onClick, children }: { on: boolean; disabled?: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button type="button" aria-pressed={on} disabled={disabled} onClick={onClick}
      className={cn('inline-flex min-h-9 items-center gap-1.5 rounded-md border px-3 text-sm transition-colors',
        on ? 'border-primary bg-accent font-medium text-foreground' : 'text-ink-2 hover:bg-surface-hover',
        disabled && 'cursor-not-allowed opacity-50 hover:bg-transparent')}>
      {on && <Check size={14} className="text-primary" />}{children}
    </button>
  )
}

function Node({ n, title, hint, children }: { n: number; title: string; hint?: string; children: React.ReactNode }) {
  return (
    <div className="border-b py-4 last:border-b-0">
      <div className="mb-2.5 flex items-baseline gap-2">
        <span className="text-xs tabular-nums text-ink-3">{n}</span>
        <h3 className="text-sm font-medium">{title}</h3>
        {hint && <span className="text-xs text-ink-3">{hint}</span>}
      </div>
      <div className="flex flex-wrap gap-2">{children}</div>
    </div>
  )
}

export function Component() {
  const can = useCan()
  const user = useSession((s) => s.user)
  const minRole = (perm: string) => user?.perm_min_role?.[perm] || '会员'
  const canGenerate = can(GENERATE_PERM)
  const today = new Date().toLocaleDateString('sv-SE', { timeZone: 'Asia/Shanghai' })

  const blockLock = (id: string) => (blockById(id)?.perms ?? []).find((p) => !can(p))
  // 方法论自动勾选的块里，没权限的不勾（只显示锁）
  const usable = (ids: string[]) => ids.filter((id) => !blockLock(id))
  const [c, setC] = useState<Choice>(() => {
    const methodIds = pack.methods.filter((m) => m.targets.includes('market')).slice(0, 1).map((m) => m.id)
    return { target: 'market', targetNames: [], period: 'day', window: 20, methodIds, blockIds: usable(defaultBlocks(pack, methodIds)),
      output: 'report', length: 'standard', tone: 'pro', mode: 'embed', model: 'general' }
  })
  const [names, setNames] = useState('')
  const [snaps, setSnaps] = useState<Record<string, BlockSnap>>({})
  const [loading, setLoading] = useState(false)
  const [copied, setCopied] = useState(false)
  const set = (p: Partial<Choice>) => { setC((x) => ({ ...x, ...p })); setCopied(false) }

  const toggleMethod = (id: string) => {
    const has = c.methodIds.includes(id)
    if (!has && c.methodIds.length >= 3) { toast('最多选 3 个方法论'); return }
    const methodIds = has ? c.methodIds.filter((x) => x !== id) : [...c.methodIds, id]
    set({ methodIds, blockIds: usable(defaultBlocks(pack, methodIds)) })
  }
  const toggleBlock = (id: string) => set({ blockIds: c.blockIds.includes(id) ? c.blockIds.filter((x) => x !== id) : [...c.blockIds, id] })
  // 还没取数时，每块都按「无此数据」占位，预览也能看到完整结构
  const shownSnaps = useMemo(() => {
    const out: Record<string, BlockSnap> = {}
    for (const id of c.blockIds) out[id] = snaps[id] ?? { name: blockById(id)?.name ?? id, status: 'missing', reason: '还没取数' }
    return out
  }, [c.blockIds, snaps])
  const choice = { ...c, targetNames: names.split(/[，,、\s]+/).filter(Boolean) }
  const prompt = useMemo(() => buildPrompt(pack, choice, shownSnaps, today), [JSON.stringify(choice), shownSnaps, today])
  const est = estimate(prompt)
  const reqs = requestCount(c.blockIds, can)

  async function load() {
    setLoading(true)
    try { setSnaps(await takeSnapshot(c.blockIds, can, (p) => `需要 ${minRole(p)}`)) }
    finally { setLoading(false); setCopied(false) }
  }
  async function copy() {
    try { await navigator.clipboard.writeText(prompt); setCopied(true); toast.success('已复制，粘贴到你常用的大模型里') }
    catch { toast.error('复制没有成功，请手动选中预览里的文字复制') }
  }

  const actions = (
    <div className="flex gap-2">
      <button type="button" onClick={load} disabled={loading || !c.blockIds.length || !canGenerate}
        className="h-9 rounded-md border px-3 text-sm hover:bg-surface-hover disabled:opacity-50">
        {loading ? '取数中…' : '取今日数据'}
      </button>
      <button type="button" onClick={copy} disabled={!canGenerate}
        className="inline-flex h-9 items-center gap-1.5 rounded-md bg-primary px-3 text-sm text-primary-foreground disabled:opacity-50">
        {copied ? <Check size={14} /> : <Copy size={14} />}{copied ? '已复制' : '复制提示词'}
      </button>
    </div>
  )

  return (
    <section>
      <PageHead title="复盘工作台" sub="按步骤选好复盘对象、方法和数据，生成一段提示词，复制到你常用的大模型里，得到一份有数据依据的盘后复盘。" />
      <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <Panel title="选择">
          <Node n={1} title="复盘什么">
            {(['market', 'industry', 'theme'] as const).map((t) => <Chip key={t} on={c.target === t} onClick={() => set({ target: t })}>{LABELS.target[t]}</Chip>)}
            {c.target !== 'market' && (
              <input value={names} onChange={(e) => { setNames(e.target.value); setCopied(false) }} aria-label={c.target === 'industry' ? '行业名称' : '题材名称'}
                placeholder={c.target === 'industry' ? '行业名称，多个用逗号隔开' : '题材名称，多个用逗号隔开'}
                className="h-9 min-w-0 flex-1 basis-56 rounded-md border bg-background px-3 text-sm" />
            )}
          </Node>
          <Node n={2} title="周期">
            {(['day', 'week', 'month'] as const).map((p) => <Chip key={p} on={c.period === p} onClick={() => set({ period: p })}>{LABELS.period[p]}</Chip>)}
            <span className="mx-1 self-center text-xs text-ink-3">对比窗口</span>
            {[5, 20, 60].map((w) => <Chip key={w} on={c.window === w} onClick={() => set({ window: w })}>{w} 日</Chip>)}
          </Node>
          <Node n={3} title="方法论" hint="选 1～3 个">
            {pack.methods.map((m) => <Chip key={m.id} on={c.methodIds.includes(m.id)} onClick={() => toggleMethod(m.id)}>{m.name}</Chip>)}
            {c.methodIds.length > 0 && (
              <p className="w-full text-xs text-ink-3">{selectedMethods(pack, c.methodIds).map((m) => `${m.name}：${m.summary}`).join(' ')}</p>
            )}
            <details className="w-full text-xs text-ink-3">
              <summary className="cursor-pointer">方法论来源与许可</summary>
              <pre className="mt-2 whitespace-pre-wrap break-words font-sans leading-relaxed">{notice}</pre>
            </details>
          </Node>
          <Node n={4} title="看哪些数据" hint="按方法论自动勾选，可以增减">
            {BLOCKS.map((b) => {
              const lock = blockLock(b.id)
              return (
                <Chip key={b.id} on={c.blockIds.includes(b.id)} disabled={!!lock} onClick={() => toggleBlock(b.id)}>
                  {b.name}{lock && <span className="inline-flex items-center gap-0.5 text-[11px] text-ink-3"><Lock size={11} />{minRole(lock)}</span>}
                </Chip>
              )
            })}
          </Node>
          <Node n={5} title="产出形式">
            {(['board', 'report', 'notes', 'checklist'] as const).map((o) => <Chip key={o} on={c.output === o} onClick={() => set({ output: o })}>{LABELS.output[o]}</Chip>)}
          </Node>
          <Node n={6} title="长短和风格">
            {(['brief', 'standard', 'detailed'] as const).map((l) => <Chip key={l} on={c.length === l} onClick={() => set({ length: l })}>{LABELS.length[l]}</Chip>)}
            <span className="mx-1 self-center text-xs text-ink-3">语气</span>
            {(['pro', 'plain'] as const).map((t) => <Chip key={t} on={c.tone === t} onClick={() => set({ tone: t })}>{LABELS.tone[t]}</Chip>)}
          </Node>
          <Node n={7} title="数据怎么给模型">
            <Chip on={c.mode === 'embed'} onClick={() => set({ mode: 'embed' })}>内嵌：把今日数据写进提示词</Chip>
            <Chip on={c.mode === 'mcp'} disabled={!MCP_READY || !can('client.mcp')} onClick={() => set({ mode: 'mcp' })}>
              MCP：让模型自己取数{!MCP_READY && <span className="text-[11px] text-ink-3">即将开放</span>}
            </Chip>
          </Node>
          <Node n={8} title="用哪个大模型" hint="只影响格式上的小调整">
            {(Object.keys(LABELS.model) as Choice['model'][]).map((m) => <Chip key={m} on={c.model === m} onClick={() => set({ model: m })}>{LABELS.model[m]}</Chip>)}
          </Node>
          <div className="pt-4">
            <div className="mb-2.5 flex items-baseline gap-2">
              <span className="text-xs tabular-nums text-ink-3">9</span>
              <h3 className="text-sm font-medium">固定约束</h3>
              <span className="text-xs text-ink-3">每次都会写进提示词，不能关闭</span>
            </div>
            <ul data-fixed-constraints className="space-y-1 text-sm text-ink-2">
              {FIXED_CONSTRAINTS.map((x) => <li key={x} className="flex gap-2"><Lock size={13} className="mt-1 shrink-0 text-ink-3" />{x}</li>)}
              <li className="flex gap-2"><Lock size={13} className="mt-1 shrink-0 text-ink-3" />结尾固定一句：「{CLOSING_LINE}」</li>
            </ul>
          </div>
        </Panel>

        <div className="space-y-6 xl:sticky xl:top-6 xl:self-start">
          <Panel title="提示词预览" hint={`约 ${est.chars.toLocaleString('zh-CN')} 字${est.tooLong ? '，偏长，部分模型可能放不下，可以减少数据块或改成简报' : ''}`}
            action={actions}>
            {!canGenerate && (
              <p className="mb-3 rounded-md bg-accent px-3 py-2 text-sm text-ink-2">生成提示词需要 {minRole(GENERATE_PERM)}。你可以先看看页面和下面的示例。</p>
            )}
            <p className="mb-3 text-xs text-ink-3">
              取一次数据要请求 {reqs.gateway + reqs.public} 个接口{reqs.public ? `（其中 ${reqs.public} 个是外围市场、宏观的公开接口）` : ''}；只在点「取今日数据」时请求，不会自动刷新。
            </p>
            <pre className="max-h-[60vh] overflow-auto whitespace-pre-wrap break-words rounded-md border bg-background p-4 text-[13px] leading-relaxed">{prompt}</pre>
          </Panel>
          <Panel title="示例输出" hint="用历史交易日生成，标明数据日期">
            <p className="text-sm text-ink-3">示例待补：方法论包第一版交付后，用一个历史交易日生成，并标明数据日期。</p>
          </Panel>
        </div>
      </div>
      {/* 窄屏上预览在所有节点下面：取数和复制固定在底部，不用翻到最后 */}
      <div className="sticky bottom-0 z-10 mt-4 flex items-center justify-between gap-3 border-t bg-background/95 py-3 backdrop-blur xl:hidden">
        <span className="text-xs text-ink-3">约 {est.chars.toLocaleString('zh-CN')} 字</span>
        {actions}
      </div>
      <Disclaimer />
    </section>
  )
}
