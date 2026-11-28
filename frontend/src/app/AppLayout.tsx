import { ArrowUpRightIcon, MenuIcon, XIcon } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { NavLink, Outlet, useLocation } from 'react-router'

import { cn } from '../components/cn'
import { Button } from '../components/ui/button'
import { focusRing } from '../components/ui/styles'
import { ThemeProvider } from '../theme/ThemeProvider'
import { navItems, type NavItem } from './nav'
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

/** The app shell: theme, skip link, header with navigation, and the page in <main>. */
export function AppLayout({ items = navItems }: { items?: NavItem[] }) {
  return (
    <ThemeProvider>
      <Shell items={items} />
    </ThemeProvider>
  )
}

function Shell({ items }: { items: NavItem[] }) {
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

          <div
            id="site-menu"
            className={cn(
              'order-last w-full md:order-none md:flex md:w-auto md:flex-1 md:items-center md:gap-4',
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
          </div>

          <div className="ml-auto flex items-center gap-1 md:ml-0">
            <ThemeToggle />
            <Button
              ref={menuButton}
              variant="ghost"
              size="icon"
              className="md:hidden"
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
        </div>
      </header>

      <main
        id={MAIN_CONTENT_ID}
        tabIndex={-1}
        className="mx-auto w-full max-w-page flex-1 px-4 py-8 outline-none sm:px-(--page-padding)"
      >
        <Outlet />
      </main>
    </div>
  )
}
