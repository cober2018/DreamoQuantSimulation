// 后台「代金券」（ZS-143 二期）：券种、发放（指定用户 / 全部已注册账号 / 兑换码 / 注册后自动发）、作废，以及「结束全员试用」
import { useState } from 'react'
import { Panel } from '@/components/shell/Panel'
import { Notice } from '@/components/shell/Notice'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { Textarea } from '@/components/ui/textarea'
import { useAdminAct, useAdminQuery } from '@/lib/admin'
import { useSession } from '@/lib/auth'
import { promptDialog } from '@/lib/dialogs'
import { cents, dateOf, dateTimeOf, yuan } from '@/lib/format'
import { QueryState } from './QueryState'

const EMPTY = { name: '', face: '', min: '0', roles: '', min_days: '0', valid_days: '30', per_user: '1', total: '', auto_register: false, note: '' }

function TrialPanel() {
  const act = useAdminAct()
  const q = useAdminQuery<any>(['trial'], '/api/v1/admin/trial')
  const t = q.data
  async function end() {
    const v = await promptDialog({ title: '结束全员试用', body: '立即生效，不能在后台恢复。所有试用账号回到真实等级（大多是免费）。请在打开付费开关之后再点。',
      confirmText: '结束试用', fields: [{ key: 'confirm', label: '输入「结束试用」确认', required: true }] })
    if (v) await act('POST', '/api/v1/admin/trial/end', { confirm: v.confirm }, '已结束全员试用')
  }
  return (
    <Panel title="全员试用">
      <QueryState q={q}>
        {t && (
          <div className="flex flex-wrap items-center gap-3 text-sm">
            {t.active ? <span>进行中：{t.role}，配置的截止 {t.configured_until ? dateTimeOf(t.configured_until) : '—'}</span>
              : t.ended_at ? <span>已于 {dateTimeOf(t.ended_at)} 结束</span> : <span>没有进行中的试用</span>}
            {t.active && <Button size="sm" variant="destructive" onClick={() => void end()}>结束全员试用</Button>}
          </div>
        )}
      </QueryState>
    </Panel>
  )
}

export function VouchersTab() {
  const act = useAdminAct()
  const q = useAdminQuery<{ items: any[] }>(['vouchers'], '/api/v1/admin/vouchers')
  const [f, setF] = useState(EMPTY)
  const [editing, setEditing] = useState<number | null>(null)
  const [codes, setCodes] = useState<string[]>([])
  const [warn, setWarn] = useState('')
  const set = (patch: Partial<typeof EMPTY>) => setF((x) => ({ ...x, ...patch }))
  // 付费开关关着时（ZS-149）：可以建券种，不能发放；测试名单里的管理员看到的 payment_enabled 是假开，要排除
  const open = useSession((s) => !!s.user?.payment_enabled && !s.user?.payment_test)

  function body(status = 'active') {
    return {
      name: f.name.trim(), face_cents: cents(f.face), min_cents: cents(f.min || '0'), roles: f.roles.trim(),
      min_days: Number(f.min_days || 0), valid_days: f.valid_days ? Number(f.valid_days) : null, per_user: Number(f.per_user || 1),
      total: f.total ? Number(f.total) : null, auto_register: f.auto_register, note: f.note, status,
    }
  }
  async function save() {
    const r = editing ? await act('PUT', `/api/v1/admin/vouchers/${editing}`, body(), '已保存')
      : await act('POST', '/api/v1/admin/vouchers', body(), '已新建券种')
    if (r.ok) { setF(EMPTY); setEditing(null); setWarn(r.data.warning || '') }
  }
  function edit(v: any) {
    setEditing(v.id)
    setF({ name: v.name, face: yuan(v.face_cents), min: yuan(v.min_cents), roles: v.roles, min_days: String(v.min_days),
      valid_days: v.valid_days ? String(v.valid_days) : '', per_user: String(v.per_user), total: v.total ? String(v.total) : '',
      auto_register: !!v.auto_register, note: v.note || '' })
  }
  async function toggle(v: any) {
    await act('PUT', `/api/v1/admin/vouchers/${v.id}`, { ...v, auto_register: !!v.auto_register, status: v.status === 'active' ? 'disabled' : 'active' },
      v.status === 'active' ? '已停用' : '已启用')
  }
  async function issue(v: any) {
    const x = await promptDialog({ title: `发「${v.name}」给指定用户`, body: '超过每人限领或总量的会跳过。', confirmText: '发放',
      fields: [{ key: 'names', label: '用户名（空格或逗号分隔）', required: true }] })
    if (x) await act('POST', `/api/v1/admin/vouchers/${v.id}/issue`, { usernames: x.names.split(/[\s,，]+/).filter(Boolean) }, '已发放')
  }
  async function issueAll(v: any) {
    const x = await promptDialog({ title: `发「${v.name}」给全部已注册账号`, body: '每个账号一张（管理员、停用、注销的不发）。重复点只会补发没发到的。',
      confirmText: '发给全部', fields: [{ key: 'confirm', label: '输入「发给全部」确认', required: true }] })
    const STOP: Record<string, string> = { total: '已到总量', issue_until: '已过发放截止', disabled: '券种已停用' }
    if (x) await act('POST', `/api/v1/admin/vouchers/${v.id}/issue-all`, { confirm: x.confirm }, (d) =>
      `发了 ${d.issued} 张；已有的 ${d.skipped_have} 个、管理员 ${d.skipped_admin} 个没发` +
      (d.stopped ? `；${STOP[d.stopped] || d.stopped}，还有 ${d.not_reached} 个没发到` : ''))
  }
  async function makeCodes(v: any) {
    const x = await promptDialog({ title: `生成「${v.name}」兑换码`, body: '兑换码只显示这一次，请当场复制。', confirmText: '生成',
      fields: [{ key: 'count', label: '数量（1–200）', required: true, type: 'number' }, { key: 'uses', label: '每个码可用次数', required: true, type: 'number' }] })
    if (!x) return
    const r = await act('POST', `/api/v1/admin/vouchers/${v.id}/codes`, { count: Number(x.count), max_uses: Number(x.uses) }, '已生成')
    if (r.ok) setCodes(r.data.codes)
  }
  async function voidAll(v: any) {
    const x = await promptDialog({ title: `作废「${v.name}」所有未使用的券`, body: '已用的不动。锁在待支付订单上的，订单关掉后直接作废；订单付了款就算用掉。作废后批量发放也不会重发。',
      confirmText: '作废', fields: [{ key: 'confirm', label: '输入「作废」确认', required: true }] })
    if (x) await act('POST', `/api/v1/admin/vouchers/${v.id}/void-unused`, { confirm: x.confirm }, '已作废')
  }

  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-4">
      <TrialPanel />
      <Panel title={<>代金券<small className="ml-2 text-xs font-normal text-ink-3">只能免费发放；一单限用一张；退款不退券（没开通就全额退款的除外）；多出的面额不找零</small></>}>
        {!open && <Notice className="mb-3">会员购买开放后才能发放。现在可以先建券种；开通当天按顺序：建券种 → 打开付费开关 → 再发券。</Notice>}
        <QueryState q={q}>
          <Table>
            <TableHeader><TableRow>{['名称', '面额', '最低消费', '适用', '有效期', '每人', '已发 / 总量', '已用', '注册自动发', '状态', ''].map((h, i) => <TableHead key={i}>{h}</TableHead>)}</TableRow></TableHeader>
            <TableBody>
              {(q.data?.items || []).map((v) => (
                <TableRow key={v.id}>
                  <TableCell>{v.name}</TableCell>
                  <TableCell className="tnum">¥{yuan(v.face_cents)}</TableCell>
                  <TableCell className="tnum">{v.min_cents ? `¥${yuan(v.min_cents)}` : '—'}</TableCell>
                  <TableCell className="text-xs">{v.roles || '全部'}{v.min_days ? `，≥ ${v.min_days} 天` : ''}</TableCell>
                  <TableCell className="text-xs">{v.valid_days ? `领后 ${v.valid_days} 天` : ''}{v.valid_until ? ` 至 ${dateOf(v.valid_until)}` : ''}</TableCell>
                  <TableCell>{v.per_user}</TableCell>
                  <TableCell className="tnum">{v.issued} / {v.total ?? '不限'}</TableCell>
                  <TableCell className="tnum">{v.used}</TableCell>
                  <TableCell>{v.auto_register ? '是' : '—'}</TableCell>
                  <TableCell>{v.status === 'active' ? '启用' : '停用'}</TableCell>
                  <TableCell>
                    <div className="flex flex-wrap gap-1">
                      <Button size="xs" variant="outline" onClick={() => edit(v)}>编辑</Button>
                      <Button size="xs" variant="outline" disabled={!open} title={open ? undefined : '会员购买开放后才能发放'} onClick={() => void issue(v)}>发给用户</Button>
                      <Button size="xs" variant="outline" disabled={!open} title={open ? undefined : '会员购买开放后才能发放'} onClick={() => void issueAll(v)}>发给全部</Button>
                      <Button size="xs" variant="outline" disabled={!open} title={open ? undefined : '会员购买开放后才能发放'} onClick={() => void makeCodes(v)}>兑换码</Button>
                      <Button size="xs" variant="outline" onClick={() => void toggle(v)}>{v.status === 'active' ? '停用' : '启用'}</Button>
                      <Button size="xs" variant="outline" onClick={() => void voidAll(v)}>作废未用</Button>
                    </div>
                  </TableCell>
                </TableRow>
              ))}
              {!q.data?.items?.length && <TableRow><TableCell colSpan={11} className="py-6 text-center text-ink-3">还没有券种</TableCell></TableRow>}
            </TableBody>
          </Table>
        </QueryState>
        {warn && <Notice tone="error" className="mt-3">{warn}</Notice>}
        {codes.length > 0 && (
          <Notice className="mt-3">兑换码（只显示这一次）：<Textarea readOnly value={codes.join('\n')} rows={Math.min(8, codes.length)} className="mt-2 font-mono text-xs" /></Notice>
        )}
      </Panel>
      <Panel title={editing ? '编辑券种' : '新建券种'}>
        <div className="grid gap-3 text-sm sm:grid-cols-3">
          <div className="grid gap-1.5"><Label htmlFor="v-name">名称</Label><Input id="v-name" value={f.name} onChange={(e) => set({ name: e.target.value })} /></div>
          <div className="grid gap-1.5"><Label htmlFor="v-face">面额（元）</Label><Input id="v-face" type="number" step="0.01" value={f.face} onChange={(e) => set({ face: e.target.value })} /></div>
          <div className="grid gap-1.5"><Label htmlFor="v-min">最低消费（元，按标价）</Label><Input id="v-min" type="number" step="0.01" value={f.min} onChange={(e) => set({ min: e.target.value })} /></div>
          <div className="grid gap-1.5"><Label htmlFor="v-roles">适用等级（逗号分隔，空为全部）</Label><Input id="v-roles" placeholder="vip,svip" value={f.roles} onChange={(e) => set({ roles: e.target.value })} /></div>
          <div className="grid gap-1.5"><Label htmlFor="v-days">套餐至少多少天（0 为不限）</Label><Input id="v-days" type="number" value={f.min_days} onChange={(e) => set({ min_days: e.target.value })} /></div>
          <div className="grid gap-1.5"><Label htmlFor="v-valid">领取后有效天数</Label><Input id="v-valid" type="number" value={f.valid_days} onChange={(e) => set({ valid_days: e.target.value })} /></div>
          <div className="grid gap-1.5"><Label htmlFor="v-per">每人最多几张（各种发放方式合计；发给全部、注册自动发各最多一张）</Label><Input id="v-per" type="number" value={f.per_user} onChange={(e) => set({ per_user: e.target.value })} /></div>
          <div className="grid gap-1.5"><Label htmlFor="v-total">总量（空为不限）</Label><Input id="v-total" type="number" value={f.total} onChange={(e) => set({ total: e.target.value })} /></div>
          <div className="grid gap-1.5"><Label htmlFor="v-note">备注</Label><Input id="v-note" value={f.note} onChange={(e) => set({ note: e.target.value })} /></div>
        </div>
        <label className="mt-3 flex cursor-pointer items-center gap-2 text-sm"><Checkbox checked={f.auto_register} onCheckedChange={(c) => set({ auto_register: !!c })} />注册后自动发放（只发给打开之后注册、验证了邮箱的账号，每人一张；同一邮箱只发一次，注销再注册也不再发）</label>
        <div className="mt-3 flex gap-2">
          <Button size="sm" disabled={!f.name.trim() || !(cents(f.face) > 0)} onClick={() => void save()}>{editing ? '保存' : '新建'}</Button>
          {editing && <Button size="sm" variant="outline" onClick={() => { setEditing(null); setF(EMPTY) }}>取消编辑</Button>}
        </div>
      </Panel>
    </div>
  )
}
