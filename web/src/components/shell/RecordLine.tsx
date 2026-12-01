import { ICP_RECORD } from '@/intro/content'
import { usePsbRecord } from '@/components/site/SiteFooter'
import { cn } from '@/lib/utils'

// 页脚的备案号一行：ICP 备案号链接工信部，公安备案号有配置时一并显示。数据页、说明页、套餐页、账号页共用
export function RecordLine({ className }: { className?: string }) {
  const psb = usePsbRecord()
  return (
    <p className={cn('flex flex-wrap gap-x-4 [&_a]:text-ink-2 [&_a:hover]:underline', className)}>
      <a href="https://beian.miit.gov.cn/" rel="noopener" target="_blank">{ICP_RECORD}<span className="sr-only">（在新窗口打开）</span></a>
      {psb && <a href={`https://beian.mps.gov.cn/#/query/webSearch?code=${psb.code}`} rel="noopener" target="_blank">{psb.text}<span className="sr-only">（在新窗口打开）</span></a>}
    </p>
  )
}
