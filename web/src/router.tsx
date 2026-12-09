import { useEffect } from 'react'
import { createBrowserRouter, Navigate, Outlet, redirect, ScrollRestoration, useLocation, useMatches, type RouteObject } from 'react-router'
import { can, restore, useSession } from '@/lib/auth'
import { PAGES, type PageDef } from '@/lib/pageCatalog'
import { AppShell } from '@/components/shell/AppShell'
import { TermsGate } from '@/components/shell/TermsGate'
import { RouteError } from '@/components/shell/RouteError'
import { loadChunk } from '@/lib/staleChunk'

// 路由元信息：对应旧版 main.js 里的 meta
// ownTitle：页面自己按内容设标题（文档每篇不同），这里不覆盖
interface Handle { title?: string; public?: boolean; bare?: boolean; perm?: string; page?: PageDef; ownTitle?: boolean }

const page = (path: string) => PAGES.find((p) => p.path === path)
// 发版后旧分块取不到时自动刷新一次（ZS-155，见 lib/staleChunk）：点链接时还没跳过去，所以直接整页打开要去的那一页
export const pendingHref = () => { const n = router.state.navigation.location; return n ? n.pathname + n.search + n.hash : null }
const lazyPage = (load: () => Promise<{ Component: React.ComponentType }>) => ({ lazy: async () => ({ Component: (await loadChunk(load, undefined, pendingHref)).Component }) })

const dataPage = (path: string): RouteObject => ({ path, handle: { title: page(path)!.title, page: page(path) } satisfies Handle })
const stub = (path: string, title: string): RouteObject => ({ path, ...lazyPage(() => import('./pages/Stub')), handle: { title, public: true, bare: true } satisfies Handle })

// 对应旧版 router.beforeEach；返回要跳转的地址，null 表示放行
function guard(pathname: string, search: string, h: Handle): string | null {
  const { user } = useSession.getState()
  // 介绍页只给未登录访客；已登录直接进平台，旧的根域名书签行为不变
  if (pathname === '/' && user) return '/overview'
  if (h.public) return null
  if (!user) return `/login?next=${encodeURIComponent(pathname + search)}`
  if (user.must_change_password && pathname !== '/account') return '/account'
  if (['/plans', '/orders', '/pay/result'].includes(pathname) && !user.payment_enabled) return '/overview'
  if (h.perm && !can(h.perm)) return '/overview'
  // 无权限的数据页改走预告页, 预告不请求数据接口
  if (h.page && !can(h.page.perm)) return `/locked/${h.page.key}`
  return null
}

function Root() {
  const ready = useSession((s) => s.ready)
  const user = useSession((s) => s.user)
  const { pathname, search } = useLocation()
  const h = (useMatches().at(-1)?.handle ?? {}) as Handle
  useEffect(() => { if (!useSession.getState().ready) void restore() }, [])
  useEffect(() => { if (!h.ownTitle) document.title = `${h.title || ''} · 知数星耀量化平台` }, [h.title, h.ownTitle])
  if (!ready) return null
  const to = guard(pathname, search, h)
  if (to) return <Navigate to={to} replace />
  if (user && user.terms_ok === false && !h.public) return <TermsGate />
  void user // 会话变化（登录、退出）时重新跑守卫
  // 滚动位置（ZW-2 补充）：跳到新页从顶部开始，后退、前进恢复当时的位置。放在 AppShell 前面：
  // 它的 useLayoutEffect 先于 AppShell 的执行，AppShell 算旧快照位移（--nav-old-dy）时读到的就是重置或恢复后的滚动位置
  return <><ScrollRestoration />{h.bare ? <Outlet /> : <AppShell />}</>
}

export const router = createBrowserRouter([{
  element: <Root />,
  errorElement: <RouteError />,
  children: [
    { path: '/', ...lazyPage(() => import('./pages/Landing')), handle: { title: '知数星耀', public: true, bare: true } satisfies Handle },
    { path: '/follow', ...lazyPage(() => import('./pages/Follow')), handle: { title: '关注知数Talk 主理人', public: true, bare: true } satisfies Handle },
    { path: '/pricing', ...lazyPage(() => import('./pages/Pricing')), handle: { title: '会员与价格', public: true, bare: true } satisfies Handle },
    stub('/mp', '小程序'),
    // 博客（ZS-162）：文章来自 web/content/blog/*.md，没有文章时列表页 noindex
    { path: '/blog', ...lazyPage(() => import('./pages/Blog')), handle: { title: '博客', public: true, bare: true, ownTitle: true } satisfies Handle },
    { path: '/blog/:slug', ...lazyPage(() => import('./pages/Blog')), handle: { title: '博客', public: true, bare: true, ownTitle: true } satisfies Handle },
    // 文档（ZS-162）：正文来自 web/content/docs/*.md
    { path: '/docs', ...lazyPage(() => import('./pages/Docs')), handle: { title: '文档', public: true, bare: true, ownTitle: true } satisfies Handle },
    { path: '/docs/:slug', ...lazyPage(() => import('./pages/Docs')), handle: { title: '文档', public: true, bare: true, ownTitle: true } satisfies Handle },
    { path: '/app', loader: () => redirect('/overview') },
    { path: '/app/states', loader: () => redirect('/overview') },
    { ...dataPage('/overview'), ...lazyPage(() => import('./pages/Overview')) },
    { ...dataPage('/themes'), ...lazyPage(() => import('./pages/Themes')) },
    // 历史复盘页已拆掉（2026-11）：开盘五分钟在参与度页，行业资金排行和领涨行业在行业页。旧地址和旧的锁定预告地址都跳转，不出现「没有这个页面」
    { path: '/history', loader: () => redirect('/participation') },
    { path: '/locked/history', loader: () => redirect('/participation') },
    { ...dataPage('/participation'), ...lazyPage(() => import('./pages/Participation')) },
    { ...dataPage('/industries'), ...lazyPage(() => import('./pages/Industries')) },
    { ...dataPage('/calendar'), ...lazyPage(() => import('./pages/Calendar')) },
    { path: '/review', ...lazyPage(() => import('./pages/Review')), handle: { title: '复盘工作台' } satisfies Handle },
    { path: '/locked/:key', ...lazyPage(() => import('./pages/Locked')), handle: { title: '会员内容' } satisfies Handle },
    { path: '/plans', ...lazyPage(() => import('./pages/Plans')), handle: { title: '会员套餐' } satisfies Handle },
    { path: '/about', ...lazyPage(() => import('./pages/About')), handle: { title: '数据与内容说明' } satisfies Handle },
    { path: '/orders', ...lazyPage(() => import('./pages/Orders')), handle: { title: '我的订单' } satisfies Handle },
    { path: '/pay/result', ...lazyPage(() => import('./pages/PayResult')), handle: { title: '支付结果' } satisfies Handle },
    { path: '/account', ...lazyPage(() => import('./pages/Account')), handle: { title: '我的账号' } satisfies Handle },
    { path: '/admin', ...lazyPage(() => import('./pages/Admin')), handle: { title: '管理后台', perm: 'admin.console' } satisfies Handle },
    { path: '/login', ...lazyPage(() => import('./pages/Login')), handle: { title: '登录', bare: true, public: true } satisfies Handle },
    { path: '/forgot-password', ...lazyPage(() => import('./pages/ForgotPassword')), handle: { title: '找回密码', bare: true, public: true } satisfies Handle },
    { path: '/terms', ...lazyPage(() => import('./pages/Terms')), handle: { title: '用户协议', public: true, bare: true } satisfies Handle },
    { path: '/privacy', ...lazyPage(() => import('./pages/Privacy')), handle: { title: '隐私政策', public: true, bare: true } satisfies Handle },
    // 不存在的地址：显示「没有这个页面」，不用框架自带的英文报错页
    stub('*', '没有这个页面'),
  ],
}])
