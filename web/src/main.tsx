import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClientProvider } from '@tanstack/react-query'
import { MotionConfig } from 'motion/react'
import { RouterProvider } from 'react-router/dom'
import './stores/theme'
import './styles/app.css'
import { queryClient } from './lib/queries'
import { pendingHref, router } from './router'
import { recoverStaleChunk } from './lib/staleChunk'

// 预加载的分块、样式取不到（多半是发版后的旧标签页）：刷新一次换新版本，正在跳转的直接打开要去的页；刷新过还不行就交给路由错误页（ZS-155）
window.addEventListener('vite:preloadError', (e) => { if (recoverStaleChunk(undefined, pendingHref())) e.preventDefault() })

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    {/* ZW-1：系统开了「减弱动态效果」时，motion 组件去掉位移和缩放，只留透明度变化 */}
    <MotionConfig reducedMotion="user">
      <QueryClientProvider client={queryClient}><RouterProvider router={router} /></QueryClientProvider>
    </MotionConfig>
  </StrictMode>,
)
