import { DISCLAIMER } from './PageFrame'
import { RecordLine } from './RecordLine'

export function Disclaimer({ text = DISCLAIMER }: { text?: string }) {
  // 说明页、套餐页的页脚：免责声明之下挂备案号，与数据页 PageFrame 一致
  return (
    <footer className="mt-8 text-xs leading-relaxed text-ink-3">
      <p>{text}</p>
      <RecordLine className="mt-2" />
    </footer>
  )
}
