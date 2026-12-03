// 路由出错时的兜底页（ZS-155）：不再显示框架自带的英文报错页。
// 发版后旧分块取不到（自动刷新过一次仍失败）显示「页面已更新，请刷新」；其他错误显示「页面出错了」。
import { useRouteError } from 'react-router'
import { EmptyState } from '@/components/site/EmptyState'
import { Button } from '@/components/ui/button'
import { isStaleChunkError } from '@/lib/staleChunk'

export function RouteError() {
  const stale = isStaleChunkError(useRouteError())
  return (
    <main className="mx-auto flex min-h-[60vh] max-w-xl items-center px-5 py-16">
      <EmptyState title={stale ? '页面已更新，请刷新' : '页面出错了'}
        desc={stale ? '网站刚发布了新版本，刷新一下就能继续用。' : '刷新试试；还不行可以先回首页。'}>
        <div className="flex gap-2">
          <Button size="sm" onClick={() => window.location.reload()}>刷新</Button>
          {!stale && <Button asChild variant="outline" size="sm"><a href="/">回到首页</a></Button>}
        </div>
      </EmptyState>
    </main>
  )
}
