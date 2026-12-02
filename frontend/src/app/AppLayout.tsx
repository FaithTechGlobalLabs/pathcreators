import { QueryClientContext, QueryClientProvider } from '@tanstack/react-query'
import { ArrowUpRightIcon, MenuIcon, XIcon } from 'lucide-react'
import { useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import { NavLink, Outlet, useLocation } from 'react-router'

import { cn } from '../components/cn'
import { Alert, AlertDescription, AlertTitle } from '../components/ui/alert'
import { Button } from '../components/ui/button'
import { focusRing } from '../components/ui/styles'
import { Toaster } from '../components/ui/toaster'
import { ThemeProvider } from '../theme/ThemeProvider'
import { visibleTo } from './auth/roles'
import { createQueryClient, useCurrentUser } from './auth/session'
import { UserMenu } from './auth/UserMenu'
import { navItems, type NavItem } from './nav'
import { RouteAnnouncer } from './RouteAnnouncer'
import { ThemeToggle } from './ThemeToggle'
import { Wordmark } from './Wordmark'

/** PathCreators lives at its own address and links back to Pathfinder (D-13). */
export const PATHFINDER_URL = 'https://pathfinder.faithtech.com'

export const MAIN_CONTENT_ID = 'main-content'

const linkBase = cn(
  'inline-flex min-h-10 items-center gap-1.5 rounded-md px-3 text-sm transition-colors',
  focusRing,
)

const navLinkClass = ({ isActive }: { isActive: boolean }) =>
  cn(
    linkBase,
    isActive
      ? 'font-semibold text-foreground underline decoration-primary decoration-2 underline-offset-8'
      : 'text-muted-foreground hover:bg-muted hover:text-foreground',
  )

/**
 * The app shell: theme, skip link, header with navigation and the signed-in person, and the
 * page in <main>, whose title, focus and announcement follow the route (`RouteAnnouncer`).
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

function Shell({ items: allItems }: { items: NavItem[] }) {
  const items = visibleTo(allItems, useCurrentUser())
  const [menuOpen, setMenuOpen] = useState(false)
  // Close the phone menu whenever the location changes, including browser back/forward.
  const location = useLocation()
  const [menuLocation, setMenuLocation] = useState(location.key)
  if (menuLocation !== location.key) {
    setMenuLocation(location.key)
    setMenuOpen(false)
  }
  const menuButton = useRef<HTMLButtonElement>(null)
  const closeMenu = () => {
    setMenuOpen(false)
  }

  // Escape closes the phone menu from anywhere and puts focus back on the menu button.
  useEffect(() => {
    if (!menuOpen) return
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return
      setMenuOpen(false)
      menuButton.current?.focus()
    }
    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.removeEventListener('keydown', onKeyDown)
    }
  }, [menuOpen])

  return (
    <div className="flex min-h-dvh flex-col bg-background text-foreground">
      <a
        href={`#${MAIN_CONTENT_ID}`}
        className={cn(
          'sr-only rounded-md bg-accent px-4 py-2 text-sm font-medium text-accent-foreground',
          'focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-50',
          focusRing,
        )}
      >
        Skip to main content
      </a>

      <header className="border-b bg-background">
        <div className="mx-auto flex w-full max-w-page flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3 sm:px-(--page-padding)">
          <Wordmark />

          {/* On phones the theme switch and the menu button sit beside the wordmark, and the
              menu opens below them: they come before it in the page too, so Tab goes from the
              menu button straight into the open menu (WCAG 2.4.3). */}
          <div className="ml-auto flex items-center gap-1 md:hidden">
            <ThemeToggle />
            <Button
              ref={menuButton}
              variant="ghost"
              size="icon"
              aria-expanded={menuOpen}
              aria-controls="site-menu"
              aria-label="Menu"
              onClick={() => {
                setMenuOpen((open) => !open)
              }}
            >
              {menuOpen ? <XIcon aria-hidden="true" /> : <MenuIcon aria-hidden="true" />}
            </Button>
          </div>

          <div
            id="site-menu"
            className={cn(
              'w-full md:flex md:w-auto md:flex-1 md:items-center md:gap-4',
              menuOpen ? 'flex flex-col gap-1 border-t pt-2' : 'hidden',
              'md:border-t-0 md:pt-0',
            )}
          >
            <nav aria-label="Main">
              <ul className="flex flex-col gap-1 md:flex-row md:items-center">
                {items.map((item) => (
                  <li key={item.id}>
                    <NavLink
                      to={item.to}
                      end={item.end}
                      className={navLinkClass}
                      onClick={closeMenu}
                    >
                      {item.label}
                    </NavLink>
                  </li>
                ))}
              </ul>
            </nav>
            <a
              href={PATHFINDER_URL}
              className={cn(
                linkBase,
                'text-muted-foreground hover:bg-muted hover:text-foreground md:ml-auto',
              )}
            >
              Pathfinder
              <ArrowUpRightIcon className="size-4" aria-hidden="true" />
            </a>
            <div className="border-t pt-2 md:border-t-0 md:pt-0">
              <UserMenu onNavigate={closeMenu} />
            </div>
          </div>

          {/* On wider screens the theme switch comes last, after the navigation. */}
          <div className="hidden items-center md:flex">
            <ThemeToggle />
          </div>
        </div>
        {/* Says the new page's name after a move (outside main, so reading the page doesn't
            repeat it). */}
        <RouteAnnouncer mainId={MAIN_CONTENT_ID} />
      </header>

      <main
        id={MAIN_CONTENT_ID}
        tabIndex={-1}
        className="mx-auto w-full max-w-page flex-1 px-4 py-8 outline-none sm:px-(--page-padding)"
      >
        <AccountSwitchNotice />
        <Outlet />
      </main>
      {/* The one toast region (polite live region), for non-blocking confirmations. */}
      <Toaster />
    </div>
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
