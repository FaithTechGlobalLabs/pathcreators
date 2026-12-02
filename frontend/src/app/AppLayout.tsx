import { QueryClientContext, QueryClientProvider } from '@tanstack/react-query'
import { ArrowUpRightIcon, BookOpenIcon } from 'lucide-react'
import { useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { Outlet, useLocation, useMatches } from 'react-router'

import { cn } from '../components/cn'
import { Alert, AlertDescription, AlertTitle } from '../components/ui/alert'
import { Badge } from '../components/ui/badge'
import { SidebarLayout, type SidebarGroup, type SidebarItem } from '../components/ui/sidebar-layout'
import { focusRing } from '../components/ui/styles'
import { Toaster } from '../components/ui/toaster'
import { useHome, type HomeRole } from '../features/home/api'
import { ThemeProvider } from '../theme/ThemeProvider'
import { hasAnyRole, primaryRole, roleLabel } from './auth/roles'
import { createQueryClient, useSession, type SessionUser } from './auth/session'
import { useSignOut } from './auth/sign-out'
import { AccountMenuItems } from './auth/UserMenu'
import { guideHref } from './guide'
import { groupNavItems, navItems, type NavChild, type NavItem } from './nav'
import { MAIN_CONTENT_ID, PATHFINDER_URL, PublicLayout } from './PublicLayout'
import { RouteAnnouncer } from './RouteAnnouncer'
import { Wordmark } from './Wordmark'

export { MAIN_CONTENT_ID, PATHFINDER_URL } from './PublicLayout'

/**
 * Which frame a page is drawn in. A route picks one with `handle: { shell: … }`; the deepest
 * route that says wins.
 * - `auto` (default): the signed-in app (left sidebar) for signed-in people, the public layout
 *   (top bar and footer) for everyone else.
 * - `public`: the public layout for everyone (the build story, the privacy page).
 * - `none`: no frame at all, for a page that brings its own (the auth pages' `AuthLayout`). The
 *   skip link, `main` and the route announcer are then the page's job (`PublicLayout` has them).
 * `fullBleed: true` lets a public page lay out its own full-width bands (the landing page).
 */
export interface ShellHandle {
  shell?: 'auto' | 'public' | 'none'
  fullBleed?: boolean
}

/** Pages that are public whoever opens them, for routes declared before `handle.shell`. */
const PUBLIC_PATHS = ['/how-this-was-built', '/privacy']

/**
 * The app shell: theme, the frame for the page (`ShellHandle`), the route announcer and the
 * toasts. Signed in, it is the left sidebar (`components/ui/sidebar-layout`) with the nav
 * registry's role-aware groups and the account menu; signed out, the public top bar and footer.
 * Nav items with `roles` are shown only to people with one of those roles (the router also
 * closes their pages, see `auth/guards.tsx`).
 */
export function AppLayout({ items = navItems }: { items?: NavItem[] }) {
  return (
    <ShellQueryProvider>
      <ThemeProvider>
        <Shell items={items} />
      </ThemeProvider>
    </ShellQueryProvider>
  )
}

/** The shell needs a query client for the session; use the app's, or bring one. */
function ShellQueryProvider({ children }: { children: ReactNode }) {
  const outer = useContext(QueryClientContext)
  const [own] = useState(() => (outer ? null : createQueryClient()))
  if (!own) return children
  return <QueryClientProvider client={own}>{children}</QueryClientProvider>
}

function useShellHandle(): ShellHandle {
  const matches = useMatches()
  const { pathname } = useLocation()
  const handle: ShellHandle = {}
  for (const match of matches) {
    const own = match.handle as ShellHandle | undefined
    if (own?.shell) handle.shell = own.shell
    if (own?.fullBleed !== undefined) handle.fullBleed = own.fullBleed
  }
  if (!handle.shell && PUBLIC_PATHS.includes(pathname.replace(/\/+$/, ''))) handle.shell = 'public'
  return handle
}

function Shell({ items }: { items: NavItem[] }) {
  const session = useSession()
  const user = session.data?.user ?? null
  const handle = useShellHandle()
  const layout =
    handle.shell === 'none' ? 'none' : handle.shell !== 'public' && user ? 'app' : 'public'

  const page = (
    <>
      <AccountSwitchNotice />
      <Outlet />
    </>
  )

  return (
    <>
      {/* One announcer for every frame, so moving between them (signing in) is still a move. */}
      <RouteAnnouncer mainId={MAIN_CONTENT_ID} layoutKey={layout} />
      {layout === 'none' && page}
      {layout === 'public' && <PublicLayout contained={!handle.fullBleed}>{page}</PublicLayout>}
      {layout === 'app' && user && (
        <SignedInLayout items={items} user={user}>
          {page}
        </SignedInLayout>
      )}
      {/* The one toast region (polite live region), for non-blocking confirmations. */}
      <Toaster />
    </>
  )
}

const HOME_ROLE_LABEL: Record<HomeRole, string> = {
  admin: 'admin',
  manager: 'event-manager',
  leader: 'leader',
  builder: 'builder',
  participant: 'member',
  newcomer: 'participant',
}

/**
 * Who you are here, for the role under your name and the guide link. Admins and event managers
 * are known from the session; anyone else from their current team (a team leader isn't a
 * "participant"). Undefined while that is loading; `failed` if it couldn't be read.
 */
function useShellRole(user: SessionUser): { role?: HomeRole; failed: boolean } {
  const admin = user.roles.includes('admin')
  const manager =
    user.roles.includes('event-manager') ||
    user.event_roles.some((grant) => grant.role === 'event-manager')
  const home = useHome(admin || manager ? null : user)
  if (admin) return { role: 'admin', failed: false }
  if (manager) return { role: 'manager', failed: false }
  return { role: home.data?.role, failed: home.isError }
}

function roleDetail(user: SessionUser, role: HomeRole | undefined, failed: boolean) {
  if (role) return roleLabel(HOME_ROLE_LABEL[role])
  if (failed) return roleLabel(primaryRole(user))
  return undefined
}

function SignedInLayout({
  items,
  user,
  children,
}: {
  items: NavItem[]
  user: SessionUser
  children: ReactNode
}) {
  const signOut = useSignOut()
  const { role, failed } = useShellRole(user)
  const detail = roleDetail(user, role, failed)
  const guide = guideHref(role)
  useMenuFocusReturn()
  const groups = useMemo<SidebarGroup[]>(
    () =>
      groupNavItems(items.filter((item) => hasAnyRole(user, item.roles))).map((group) => ({
        label: group.label,
        items: group.items.map(toSidebarItem),
      })),
    [items, user],
  )

  return (
    <SidebarLayout
      brand={<Wordmark />}
      brandCollapsed={<Wordmark collapsed />}
      groups={groups}
      mainId={MAIN_CONTENT_ID}
      account={{
        name: user.display_name,
        detail,
        menu: <AccountMenuItems user={user} signOut={signOut} guideHref={guide} />,
      }}
      sidebarFooter={
        <div className="grid w-full gap-1">
          <GuideLink href={guide} />
          <PathfinderLink />
        </div>
      }
    >
      {children}
    </SidebarLayout>
  )
}

/**
 * When the phone menu closes, focus goes back to its button. The sheet is opened by a plain
 * button rather than its own trigger, so the dialog doesn't know where to return focus to
 * (components/ui/sidebar-layout); this puts it there when it would otherwise be lost.
 */
function useMenuFocusReturn() {
  useEffect(() => {
    const button = document.querySelector<HTMLButtonElement>(
      '[data-slot="top-bar"] button[aria-expanded]',
    )
    if (!button) return
    let timer = 0
    // The sheet animates out before it lets go of focus: wait for that, at most a second.
    const settle = (tries: number) => {
      const active = document.activeElement
      if (!active || active === document.body) {
        button.focus()
        return
      }
      if (active.closest('[role="dialog"]') && tries > 0) {
        timer = window.setTimeout(() => {
          settle(tries - 1)
        }, 50)
      }
    }
    const observer = new MutationObserver(() => {
      if (button.getAttribute('aria-expanded') !== 'false') return
      window.clearTimeout(timer)
      timer = window.setTimeout(() => {
        settle(20)
      }, 0)
    })
    observer.observe(button, { attributes: true, attributeFilter: ['aria-expanded'] })
    return () => {
      observer.disconnect()
      window.clearTimeout(timer)
    }
  }, [])
}

function toSidebarItem(item: NavItem): SidebarItem {
  const Icon = item.icon
  return {
    to: item.to,
    label: item.label,
    end: item.end,
    icon: Icon ? <Icon /> : undefined,
    badge: item.useBadge ? <NavBadge useBadge={item.useBadge} /> : undefined,
    children: item.children?.map(toSidebarChild),
  }
}

function toSidebarChild(child: NavChild) {
  return {
    to: child.to,
    label: child.label,
    end: child.end,
    badge: child.useBadge ? <NavBadge useBadge={child.useBadge} /> : undefined,
  }
}

/** Runs a nav item's badge hook in its own component, so the hook order never changes. */
function NavBadge({ useBadge }: { useBadge: () => ReactNode }) {
  const value = useBadge()
  if (value === null || value === undefined || value === false || value === 0) return null
  if (typeof value === 'number') {
    return (
      <Badge variant="warning" className="tabular-nums">
        {value}
        <span className="sr-only"> need you</span>
      </Badge>
    )
  }
  return value
}

const footerLink = cn(
  'flex min-h-9 w-full items-center gap-3 rounded-md px-2.5 text-sm text-muted-foreground transition-colors hover:bg-hover hover:text-foreground [&_svg]:size-4',
  'in-data-collapsed:justify-center in-data-collapsed:px-0',
  focusRing,
  'focus-visible:ring-offset-sidebar',
)

/**
 * "Help guide" at the bottom of the sidebar: the user guide's tutorial for your role, in this
 * tab (a plain link: the guide is static pages at /guide/, not a route of the app).
 */
function GuideLink({ href }: { href: string }) {
  return (
    <a href={href} className={footerLink}>
      <BookOpenIcon aria-hidden="true" />
      <span className="in-data-collapsed:sr-only">Help guide</span>
    </a>
  )
}

/** "Pathfinder ↗" at the bottom of the sidebar (D-13); the icon alone on the collapsed rail. */
function PathfinderLink() {
  return (
    <a href={PATHFINDER_URL} className={footerLink}>
      <ArrowUpRightIcon aria-hidden="true" />
      <span className="in-data-collapsed:sr-only">Pathfinder</span>
    </a>
  )
}

interface AccountSwitchState {
  accountSwitch?: { from: string; to: string }
}

/**
 * After a sign-in that replaced a different account in this browser, say so plainly: a
 * sign-in link someone else sent could otherwise put you in their account unnoticed.
 */
function AccountSwitchNotice() {
  const location = useLocation()
  const change = (location.state as AccountSwitchState | null)?.accountSwitch
  if (!change) return null
  return (
    <Alert variant="info" className="mb-6">
      <AlertTitle>
        You switched accounts: you're now signed in as {change.to}, not {change.from}.
      </AlertTitle>
      <AlertDescription>
        If you didn't mean to, sign out and sign in again with your own email.
      </AlertDescription>
    </Alert>
  )
}
