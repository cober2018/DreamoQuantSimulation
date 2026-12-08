// 复盘工作台（ZS-172）提示词组装：纯函数，不引用页面模块，检查脚本直接用 node 跑。
// 红线（总方案第二节，总控定）写死在这里：不管页面怎么选、方法论包里写了什么，都一字不差地拼进提示词，没有开关。

export const FIXED_CONSTRAINTS: readonly string[] = Object.freeze([
  '不输出买卖、超配或低配、仓位、目标价、个股推荐；不预测涨跌。',
  '只用提示词里给的数据。没有的数据写「无此数据」，不能编。',
  '每个数字都写明数据日期。数据缺失或延迟时照实说明，不把数据问题当成市场现象来解读。',
])
export const CLOSING_LINE = '内容仅作复盘参考，不构成投资建议。'

export interface PackField { key: string; label?: string; unit?: string }
export interface PackStep { title: string; instruction: string; uses?: string[] }
export interface PackSection { title: string; content: string }
export interface PackNote { text: string; until?: string | null; blocks?: string[] }
export interface PackRule { lens?: string; order?: number; when: string; label: string; fallback?: string }
export interface PackMissing { blocks: string[]; text: string }
export interface PackMethod {
  id: string; name: string; summary: string
  targets: string[]; periods: string[]; compare_windows?: number[]
  data_blocks: { required: string[]; optional?: string[] }
  steps: PackStep[]; rules?: PackRule[]; output_sections: PackSection[]
  missing_data?: PackMissing[]
  data_notes?: (PackNote | string)[]; forbidden?: string[]
  source: { type: string; note: string; license: string | null }
  prompt_budget_chars?: number
}
export interface Pack {
  pack_version: string; generated_at?: string
  fixed_constraints?: string[]; closing_line?: string
  writing_rules?: string[]; common_forbidden?: string[]; common_data_notes?: PackNote[]
  data_blocks?: Record<string, { name?: string; fields?: PackField[] }>
  methods: PackMethod[]
}

export type Target = 'market' | 'industry' | 'theme'
export type Period = 'day' | 'week' | 'month'
export type OutputKind = 'board' | 'report' | 'notes' | 'checklist'
export type Length = 'brief' | 'standard' | 'detailed'
export type Tone = 'pro' | 'plain'
export type Mode = 'embed' | 'mcp'
export type Model = 'general' | 'deepseek' | 'doubao' | 'kimi' | 'qwen' | 'chatgpt' | 'claude'

export interface Choice {
  target: Target; targetNames: string[]
  period: Period; window: number
  methodIds: string[]; blockIds: string[]
  output: OutputKind; length: Length; tone: Tone
  mode: Mode; model: Model
}

/** 每块数据的快照：ok 带表格文本和数据日期；其余状态一律写「无此数据」并说明原因 */
export interface BlockSnap {
  name: string
  status: 'ok' | 'locked' | 'missing' | 'error' | 'skipped'
  date?: string | null
  text?: string
  reason?: string
}

export const LABELS = {
  target: { market: '全市场', industry: '指定行业', theme: '指定题材' } as Record<Target, string>,
  period: { day: '今日复盘', week: '本周复盘', month: '本月复盘' } as Record<Period, string>,
  output: { board: '复盘看板', report: '复盘报告', notes: '盘后要点纪要', checklist: '复盘清单' } as Record<OutputKind, string>,
  length: { brief: '简报（约 300 字）', standard: '标准', detailed: '详细' } as Record<Length, string>,
  tone: { pro: '专业', plain: '通俗' } as Record<Tone, string>,
  model: { general: '通用', deepseek: 'DeepSeek', doubao: '豆包', kimi: 'Kimi', qwen: '通义', chatgpt: 'ChatGPT', claude: 'Claude' } as Record<Model, string>,
}

const OUTPUT_HINT: Record<OutputKind, string> = {
  board: '用表格加分节小标题排成一页「复盘看板」：每个小节先给一张数据表，再写两三句解读。',
  report: '写成一篇分节的复盘报告，每节先写结论性的事实描述，再写依据的数据。',
  notes: '写成盘后要点纪要：短句、分条，每条一个要点，不展开论述。',
  checklist: '写成复盘清单：每一项写「看了什么数据 → 看到了什么」，逐条列出。',
}
const LENGTH_HINT: Record<Length, string> = {
  brief: '总长约 300 字。', standard: '总长 800～1500 字。', detailed: '总长 2000～3500 字，可以展开每一步的依据。',
}
const TONE_HINT: Record<Tone, string> = {
  pro: '语气专业、克制，用行业通用术语。', plain: '语气通俗，第一次出现的术语用一句话解释。',
}
// 不支持网页或富格式输出的模型：看板改成纯表格
const NO_HTML: Model[] = ['general', 'deepseek', 'doubao', 'kimi', 'qwen']

/** 数据注意事项：过了 until 日期的不再写进提示词；带 blocks 的只在选了其中某块时写 */
export function activeNotes(notes: (PackNote | string)[] | undefined, today: string, blockIds?: string[]): string[] {
  return (notes ?? [])
    .map((n): PackNote => (typeof n === 'string' ? { text: n, until: null } : n))
    .filter((n) => !n.until || n.until >= today)
    .filter((n) => !blockIds || !n.blocks?.length || n.blocks.some((b) => blockIds.includes(b)))
    .map((n) => n.text)
}

export function selectedMethods(pack: Pack, ids: string[]): PackMethod[] {
  return ids.map((id) => pack.methods.find((m) => m.id === id)).filter((m): m is PackMethod => !!m).slice(0, 3)
}

/** 方法论默认勾选的数据块：必需 + 可选（用户可以再增减） */
export function defaultBlocks(pack: Pack, methodIds: string[]): string[] {
  const out: string[] = []
  for (const m of selectedMethods(pack, methodIds)) for (const b of [...m.data_blocks.required, ...(m.data_blocks.optional ?? [])]) if (!out.includes(b)) out.push(b)
  return out
}

function dedupe(xs: string[]): string[] { return [...new Set(xs.map((x) => x.trim()).filter(Boolean))] }

/** 组装完整提示词。红线和结尾句不受 choice、pack 影响，始终在最后一段 */
export function buildPrompt(pack: Pack, choice: Choice, snaps: Record<string, BlockSnap>, today: string): string {
  const methods = selectedMethods(pack, choice.methodIds)
  const L: string[] = []
  const who = choice.target === 'market' ? 'A 股全市场' : `${LABELS.target[choice.target]}：${choice.targetNames.join('、') || '（未填写）'}`

  L.push('# 任务')
  L.push(`你是一名盘后复盘助理。请根据下面给出的数据，对${/^[A-Za-z0-9]/.test(who) ? ' ' : ''}${who}做一次${LABELS.period[choice.period]}，对比窗口为近 ${choice.window} 个交易日。`)
  L.push('只做已发生事实的整理和解读，不做任何交易建议。')
  L.push('')

  L.push('# 方法')
  if (!methods.length) L.push('未选择方法论：按「整体 → 结构 → 资金 → 事件」的顺序整理。')
  methods.forEach((m, i) => {
    L.push(`## 方法 ${i + 1}：${m.name}`)
    L.push(m.summary)
    m.steps.forEach((s, j) => L.push(`${j + 1}. ${s.title}：${s.instruction}`))
    if (m.rules?.length) {
      L.push('判断规则（每个视角从上往下，命中第一条即停）：')
      for (const lens of dedupe(m.rules.map((r) => r.lens ?? ''))) {
        const rs = m.rules.filter((r) => (r.lens ?? '') === lens).sort((a, b) => (a.order ?? 0) - (b.order ?? 0))
        if (lens) L.push(`${lens}：`)
        rs.forEach((r) => L.push(`- ${r.when} → ${r.label}${r.fallback ? `（${r.fallback}）` : ''}`))
      }
    }
    // 选了的块里有取不到的（没权限、没数据、没勾选），按方法论包的说法告诉模型怎么写
    for (const md of m.missing_data ?? []) if (md.blocks.some((b) => snaps[b]?.status !== 'ok')) L.push(`缺数据时：${md.text}`)
    const notes = activeNotes(m.data_notes, today, choice.blockIds)
    if (notes.length) { L.push('数据注意：'); notes.forEach((n) => L.push(`- ${n}`)) }
    const extra = dedupe(m.forbidden ?? [])
    if (extra.length) { L.push('本方法另外不写：'); extra.forEach((f) => L.push(`- ${f}`)) }
    L.push('')
  })

  L.push('# 数据')
  const common = activeNotes(pack.common_data_notes, today, choice.blockIds)
  if (common.length) { L.push('数据注意：'); common.forEach((n) => L.push(`- ${n}`)); L.push('') }
  if (choice.mode === 'mcp') {
    L.push('数据不在本提示词里。请用「知数星耀数据」MCP 工具按需取数，只调用下面列出的数据，取不到的写「无此数据」：')
    choice.blockIds.forEach((id) => L.push(`- ${snaps[id]?.name ?? id}`))
  } else {
    for (const id of choice.blockIds) {
      const s = snaps[id]
      if (!s) continue
      L.push(`## ${s.name}${s.status === 'ok' && s.date ? `（数据日期 ${s.date}）` : ''}`)
      L.push(s.status === 'ok' && s.text ? s.text : `无此数据${s.reason ? `（${s.reason}）` : ''}`)
      L.push('')
    }
  }
  L.push('')

  L.push('# 输出')
  L.push(`形式：${LABELS.output[choice.output]}。${OUTPUT_HINT[choice.output]}`)
  if (choice.output === 'board' && NO_HTML.includes(choice.model)) L.push('不要输出网页代码，用 Markdown 表格。')
  const sections = dedupe(methods.flatMap((m) => m.output_sections.map((s) => `${s.title}：${s.content}`)))
  if (sections.length) { L.push('小节：'); sections.forEach((s) => L.push(`- ${s}`)) }
  L.push(`长短：${LENGTH_HINT[choice.length]}${TONE_HINT[choice.tone]}`)
  const rules = dedupe(pack.writing_rules ?? [])
  if (rules.length) { L.push('写法：'); rules.forEach((r) => L.push(`- ${r}`)) }
  L.push('')

  // 红线：写死的三条在前，方法论包顶层的通用约束跟在后面（只能加，不能删）
  L.push('# 必须遵守')
  // 包里那条「结尾固定一句」和下面写死的结尾句重复，不再写
  dedupe([...FIXED_CONSTRAINTS, ...(pack.fixed_constraints ?? []).filter((c) => !c.includes(CLOSING_LINE))]).forEach((c) => L.push(`- ${c}`))
  const never = dedupe(pack.common_forbidden ?? [])
  if (never.length) { L.push('- 以下内容一律不写：'); never.forEach((c) => L.push(`  - ${c}`)) }
  L.push(`- 结尾单独一行写：「${CLOSING_LINE}」`)
  return L.join('\n').replace(/\n{3,}/g, '\n\n').trim() + '\n'
}

/** 字数估算：按字符数算；超过 maxChars 时提示部分模型放不下 */
export function estimate(text: string, maxChars = 24000): { chars: number; tooLong: boolean } {
  const chars = [...text].length
  return { chars, tooLong: chars > maxChars }
}
