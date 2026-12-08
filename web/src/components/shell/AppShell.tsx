import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { Link, Outlet, useLocation, useNavigate, useNavigation, useNavigationType } from 'react-router'
import { CreditCard, Info, Menu, NotebookPen, ShieldCheck, UserRound, X } from 'lucide-react'
import { REVIEW_ENTRY_OPEN } from '@/review/entry'
import { motion } from 'motion/react'
import type { ComponentType } from 'react'
import { PAGES } from '@/lib/pageCatalog'
import { payOn, trialText, useCan, useSession } from '@/lib/auth'
import { cn } from '@/lib/utils'
import { clearPending, commitCard, idleCard } from '@/lib/cardVt'
import { BrandMark } from './BrandMark'
import { DialogHost } from './DialogHost'
import { useDrawer, useMobile } from './useDrawer'
import { PAGE_ICONS } from './pageIcons'
import { ThemeToggle } from './ThemeToggle'
import { Watermark } from './Watermark'

// ZW-2：转场开始时（旧快照截下的那一刻）页面的滚动位置。新页提交后滚动可能被收短的页面夹回去，
// 旧快照要按这个差值留在用户原来看到的位置，不能跟着跳到顶部
let lastScrollY = 0
if (typeof window !== 'undefined') window.addEventListener('scroll', () => { lastScrollY = window.scrollY }, { passive: true })

// ZW-2：侧栏切页的方向。点击时比较目标项和当前项在侧栏里的先后，写到 <html data-nav-dir>，转场样式按它决定新页从哪边进来
function navOrder(): string[] {
  // 没有权限的数据页直接链到预告页（/locked/<key>），方向按对应的数据页算
  return [...document.querySelectorAll<HTMLAnchorElement>('aside nav a[href], aside [data-nav-foot] a[href]')]
    .map((a) => (a.getAttribute('href') || '').replace(/^\/locked\//, '/'))
}

function NavItem({ to, active, icon: Icon, children, onClick }: { to: string; active: boolean; icon: ComponentType<{ size?: number }>; children: React.ReactNode; onClick?: (e: React.MouseEvent<HTMLAnchorElement>) => void }) {
  return (
    <Link to={to} viewTransition onClick={onClick} aria-current={active ? 'page' : undefined}
      className={cn('relative flex items-center gap-2.5 rounded-md px-3 py-2 text-sm text-ink-2 transition-colors hover:text-foreground', active ? 'font-medium text-foreground' : 'hover:bg-surface-hover')}>
      {/* 选中底色在导航项之间滑动（共享 layoutId），金色细条是官网"当前项"的标记 */}
      {active && (
        <motion.span layoutId="nav-active" className="absolute inset-0 rounded-md bg-accent" transition={{ type: 'spring', bounce: 0.15, duration: 0.45 }}>
          <span className="absolute inset-y-2.5 left-0 w-0.5 rounded bg-primary" />
        </motion.span>
      )}
      <span className={cn('relative', active && 'text-primary')}><Icon size={16} /></span>
      <span className="relative flex min-w-0 flex-1 items-center">{children}</span>
    </Link>
  )
}

export function AppShell() {
  const { pathname } = useLocation()
  const user = useSession((s) => s.user)
  const can = useCan()
  const [open, setOpen] = useState(false)
  const navigation = useNavigation()
  const navType = useNavigationType()
  const navigate = useNavigate()
  // 选中底色在点击时就移到目标项（不等分块加载完、页面提交）：用正在进行的跳转的目标地址（ZW-2）
  const current = navigation.location?.pathname ?? pathname
  const selected = current.startsWith('/locked/') ? `/${current.split('/')[2]}` : current
  const close = () => setOpen(false)
  const focusTitle = useRef(false)
  const asideRef = useRef<HTMLElement>(null)
  const overlayRef = useRef<HTMLDivElement>(null)
  const menuRef = useRef<HTMLButtonElement>(null)
  const mobile = useMobile()
  const { closeAndReturn } = useDrawer({ open, setOpen, mobile, aside: asideRef, overlay: overlayRef, menu: menuRef })

  // 侧栏点击：记方向、切页后把焦点移到新页标题；手机抽屉开着时先收起抽屉，收好再跳转，避免转场快照截到半收起的抽屉
  const onNav = (to: string) => (e: React.MouseEvent<HTMLAnchorElement>) => {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return
    clearPending()   // 点了卡片又马上点侧栏：卡片标题上的名字清掉，避免重名
    const order = navOrder()
    const from = order.indexOf(selected), dest = order.indexOf(to.replace(/^\/locked\//, '/'))
    if (from >= 0 && dest >= 0 && from !== dest) document.documentElement.dataset.navDir = dest > from ? 'down' : 'up'
    else delete document.documentElement.dataset.navDir
    focusTitle.current = to !== pathname
    lastScrollY = window.scrollY
    if (!open) return
    e.preventDefault()
    close()
    const aside = asideRef.current
    let done = false
    const go = () => { if (done) return; done = true; aside?.removeEventListener('transitionend', onEnd); navigate(to, { viewTransition: true }) }
    // 只认抽屉自己的位移结束（子元素的颜色过渡也会冒泡上来，不能算）
    const onEnd = (e: TransitionEvent) => { if (e.target === aside && /transform|translate/.test(e.propertyName)) go() }
    aside?.addEventListener('transitionend', onEnd)
    window.setTimeout(go, 450)   // 抽屉收起 400ms（ZW-6），transitionend 没来时兜底
  }

  // 新页 DOM 已提交、新快照还没截：算旧快照要补的位移（新滚动位置 − 旧滚动位置）。
  // 新滚动位置已经由 router.tsx 里先执行的 ScrollRestoration 重置到顶部（或后退时恢复）
  useLayoutEffect(() => {
    document.documentElement.style.setProperty('--nav-old-dy', `${window.scrollY - lastScrollY}px`)
    if (commitCard(pathname, navType === 'POP')) focusTitle.current = true   // ZW-3：从总览卡片进来，焦点同样给新页 h1
  }, [pathname])

  // ZW-3：导航结束但没到卡片的目标页（被打断、分块取不到）时清掉卡片标题上的名字
  useEffect(() => { if (navigation.state === 'idle') idleCard(pathname) }, [navigation.state, pathname])

  useEffect(() => {
    if (!focusTitle.current) return
    focusTitle.current = false
    const id = requestAnimationFrame(() => document.querySelector<HTMLElement>('main [data-page-title]')?.focus({ preventScroll: true }))
    const t = window.setTimeout(() => { delete document.documentElement.dataset.navDir }, 600)
    return () => { cancelAnimationFrame(id); window.clearTimeout(t) }
  }, [pathname])
  // 入口对所有登录用户可见并标锁, 用作会员内容预告; 真正的权限边界在服务端
  const minRole = (perm: string) => user?.perm_min_role?.[perm] || '会员'

  const expireDays = (() => {
    const t = user?.member_expires_at
    if (!t) return null
    const d = Math.ceil((t * 1000 - Date.now()) / 86400000)
    return d >= 0 && d <= 7 ? d : null
  })()
  const expireDate = user?.member_expires_at ? new Date(user.member_expires_at * 1000).toLocaleDateString('zh-CN') : ''

  return (
    <div className="min-h-screen bg-background lg:flex">
      <div inert={mobile && open} className="flex items-center gap-3 border-b px-4 py-3 lg:hidden">
        <button ref={menuRef} type="button" aria-label="打开导航" aria-expanded={open} onClick={() => setOpen(true)} className="grid size-9 place-items-center rounded-md border"><Menu size={18} /></button>
        <BrandMark size={24} /><span style={{ fontFamily: 'var(--font-display)' }} className="text-lg">知数星耀</span>
      </div>
      {/* ZW-6：遮罩一直挂着，和抽屉同一个时长曲线淡入淡出（原来直接出现、直接消失，关的时候先没了一闪） */}
      <div ref={overlayRef} aria-hidden="true" onClick={closeAndReturn}
        className={cn('fixed inset-0 z-40 bg-black/30 transition-opacity duration-[400ms] ease-[cubic-bezier(.32,.72,0,1)] lg:hidden', open ? 'opacity-100' : 'pointer-events-none opacity-0')} />
      <aside ref={asideRef} {...(mobile ? { role: 'dialog', 'aria-modal': open, 'aria-label': '导航' } : {})} inert={mobile && !open}
        className={cn('fixed inset-y-0 left-0 z-50 flex w-[232px] shrink-0 flex-col overflow-y-auto border-r bg-background transition-transform duration-[400ms] ease-[cubic-bezier(.32,.72,0,1)] max-lg:touch-pan-y lg:sticky lg:top-0 lg:z-auto lg:h-screen lg:translate-x-0', open ? 'translate-x-0' : '-translate-x-full')}>
        <div className="flex items-center gap-2.5 py-5 pl-5 pr-3">
          <BrandMark size={28} />
          <div className="min-w-0 flex-1">
            <div className="text-lg leading-tight" style={{ fontFamily: 'var(--font-display)' }}>知数星耀</div>
            <div className="text-[11px] text-ink-3">市场事实与历史统计</div>
          </div>
          <ThemeToggle className="!size-8" />
          <button type="button" aria-label="关闭导航" onClick={closeAndReturn} className="grid size-8 place-items-center rounded-md lg:hidden"><X size={16} /></button>
        </div>
        <nav className="flex flex-col gap-0.5 px-3">
          {PAGES.map((p) => (
            <NavItem key={p.path} to={can(p.perm) ? p.path : `/locked/${p.key}`} icon={PAGE_ICONS[p.key]} active={selected === p.path}
              onClick={onNav(can(p.perm) ? p.path : `/locked/${p.key}`)}>
              <span>{p.title}</span>
              {!can(p.perm) && <span className="ml-auto text-[11px] text-ink-3">{minRole(p.perm)}</span>}
            </NavItem>
          ))}
          {/* 复盘工作台（ZS-172）：所有登录用户都能进来看；能不能生成提示词在页面里按权限判断 */}
          {REVIEW_ENTRY_OPEN && <NavItem to="/review" icon={NotebookPen} active={selected === '/review'} onClick={onNav('/review')}>复盘工作台</NavItem>}
          <NavItem to="/about" icon={Info} active={selected === '/about'} onClick={onNav('/about')}>数据与内容说明</NavItem>
        </nav>
        <div className="mt-4 border-t px-3 pt-2">
          {trialText(user) && <div className="px-3 py-2 text-xs text-ink-3">{trialText(user)}</div>}
          <div data-nav-foot className="flex flex-col gap-0.5">
            {payOn() && <NavItem to="/plans" icon={CreditCard} active={selected === '/plans'} onClick={onNav('/plans')}>会员套餐</NavItem>}
            <NavItem to="/account" icon={UserRound} active={selected === '/account'} onClick={onNav('/account')}>我的账号 · {user?.role_label}</NavItem>
            {can('admin.console') && <NavItem to="/admin" icon={ShieldCheck} active={selected === '/admin'} onClick={onNav('/admin')}>管理后台</NavItem>}
          </div>
        </div>
      </aside>
      <main inert={mobile && open} className="dot-field min-w-0 flex-1"><div className="nav-page mx-auto w-full max-w-[1920px] px-4 py-4 sm:px-9 sm:py-7">
        {expireDays !== null && (
          <div className="mb-4 rounded-md border border-[var(--c-warn)]/40 bg-[var(--c-warn)]/10 px-4 py-3 text-sm">
            {user?.role_label} 将于 {expireDays} 天后到期（{expireDate}）{payOn() && <> · <Link className="underline" to="/plans">续期请查看会员套餐</Link></>}
          </div>
        )}
        <Outlet />
      </div></main>
      <Watermark />
      <DialogHost />
    </div>
  )
}
