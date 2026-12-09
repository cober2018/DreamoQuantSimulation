// 文档和博客用的 Markdown（ZS-162）：只支持文稿里用到的写法，构建期和浏览器里都能跑，不引入第三方库。
// 支持：## / ### 标题（自动生成锚点）、段落、- 列表、1. 列表、表格、> 引用、> [!NOTE] / > [!WARNING] 提示框、---、
// **粗体**、`代码`、[链接](地址)、![说明](地址 "图注")。图片地址写 shot:<编号> 时是「待补截图」占位，截图到位后换成真实路径。
// 正文都是自己写的文稿，仍然先转义再套标签，不放行任意 HTML。

export interface Heading { level: 2 | 3; id: string; text: string }
export interface Doc { slug: string; meta: Record<string, string>; html: string; headings: Heading[]; shots: { key: string; alt: string; caption: string }[] }

const esc = (s: string) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;')
// 锚点：去掉标点和空格，保留中文、字母、数字和连字符
export const slugify = (s: string) => s.replace(/<[^>]+>/g, '').replace(/[\s·、，,。：:（）()「」『』/？?！!*`]+/g, '-').replace(/^-+|-+$/g, '').toLowerCase()

function inline(s: string): string {
  return esc(s)
    .replace(/`([^`]+)`/g, '<code>$1</code>')
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
    .replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (_, t, href) => {
      const ext = /^https?:/.test(href)
      return `<a href="${href}"${ext ? ' target="_blank" rel="noopener noreferrer"' : ''}>${t}</a>`
    })
}

export function parseFrontmatter(src: string): { meta: Record<string, string>; body: string } {
  const m = src.match(/^---\n([\s\S]*?)\n---\n?/)
  if (!m) return { meta: {}, body: src }
  const meta: Record<string, string> = {}
  for (const line of m[1].split('\n')) {
    const i = line.indexOf(':')
    if (i > 0) meta[line.slice(0, i).trim()] = line.slice(i + 1).trim()
  }
  return { meta, body: src.slice(m[0].length) }
}

export function render(body: string): Pick<Doc, 'html' | 'headings' | 'shots'> {
  const lines = body.replace(/\r\n/g, '\n').split('\n')
  const out: string[] = []
  const headings: Heading[] = []
  const shots: Doc['shots'] = []
  const used = new Set<string>()
  let i = 0
  const para: string[] = []
  const flush = () => { if (para.length) { out.push(`<p>${inline(para.join(''))}</p>`); para.length = 0 } }

  while (i < lines.length) {
    const line = lines[i]
    const t = line.trim()
    if (!t) { flush(); i++; continue }
    let m: RegExpMatchArray | null
    if ((m = t.match(/^(#{2,3}) (.+)$/))) {
      flush()
      const level = m[1].length as 2 | 3
      let id = slugify(m[2]); let n = 2
      while (used.has(id)) id = `${slugify(m[2])}-${n++}`
      used.add(id)
      headings.push({ level, id, text: m[2].replace(/\*\*/g, '') })
      out.push(`<h${level} id="${id}">${inline(m[2])}</h${level}>`)
      i++; continue
    }
    if (t === '---') { flush(); out.push('<hr />'); i++; continue }
    if ((m = t.match(/^!\[([^\]]*)\]\((\S+?)(?: "([^"]*)")?\)$/))) {
      flush()
      const [, alt, src, caption = ''] = m
      if (src.startsWith('shot:')) {
        shots.push({ key: src.slice(5), alt, caption })
        out.push(`<figure class="doc-shot"><div class="doc-shot-todo" role="img" aria-label="${esc(alt)}">截图待补：${esc(alt)}</div>${caption ? `<figcaption>${esc(caption)}</figcaption>` : ''}</figure>`)
      } else {
        out.push(`<figure class="doc-shot"><img src="${esc(src)}" alt="${esc(alt)}" loading="lazy" decoding="async" />${caption ? `<figcaption>${esc(caption)}</figcaption>` : ''}</figure>`)
      }
      i++; continue
    }
    if (t.startsWith('>')) {
      flush()
      const block: string[] = []
      while (i < lines.length && lines[i].trim().startsWith('>')) { block.push(lines[i].trim().replace(/^>\s?/, '')); i++ }
      const kind = block[0]?.match(/^\[!(NOTE|WARNING)\]$/)?.[1]
      const text = (kind ? block.slice(1) : block).join('')
      out.push(kind ? `<aside class="doc-callout doc-callout-${kind.toLowerCase()}"><p class="doc-callout-title">${kind === 'NOTE' ? '说明' : '注意'}</p><p>${inline(text)}</p></aside>`
        : `<blockquote><p>${inline(text)}</p></blockquote>`)
      continue
    }
    if (/^[-*] /.test(t) || /^\d+\. /.test(t)) {
      flush()
      const ordered = /^\d+\. /.test(t)
      const items: string[] = []
      while (i < lines.length && (ordered ? /^\d+\. /.test(lines[i].trim()) : /^[-*] /.test(lines[i].trim()))) {
        items.push(lines[i].trim().replace(/^([-*]|\d+\.) /, '')); i++
      }
      out.push(`<${ordered ? 'ol' : 'ul'}>${items.map((x) => `<li>${inline(x)}</li>`).join('')}</${ordered ? 'ol' : 'ul'}>`)
      continue
    }
    if (t.startsWith('|') && /^\|[\s|:-]+\|$/.test(lines[i + 1]?.trim() ?? '')) {
      flush()
      const cells = (row: string) => row.trim().replace(/^\||\|$/g, '').split('|').map((c) => c.trim())
      const head = cells(t); i += 2
      const rows: string[][] = []
      while (i < lines.length && lines[i].trim().startsWith('|')) { rows.push(cells(lines[i])); i++ }
      out.push(`<div class="doc-table"><table><thead><tr>${head.map((h) => `<th>${inline(h)}</th>`).join('')}</tr></thead><tbody>${rows.map((r) => `<tr>${r.map((c) => `<td>${inline(c)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`)
      continue
    }
    para.push(t); i++
  }
  flush()
  return { html: out.join('\n'), headings, shots }
}

export function parseDoc(slug: string, src: string): Doc {
  const { meta, body } = parseFrontmatter(src)
  return { slug, meta, ...render(body) }
}

/** 「快速开始=/docs/quickstart; 指标手册=/docs/indicators」→ 按钮列表 */
export const parseLinks = (s = '') => s.split(';').map((x) => x.trim()).filter(Boolean).map((x) => { const [label, to] = x.split('='); return { label: label.trim(), to: (to || '').trim() } })
