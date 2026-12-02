import { ArrowUpRightIcon } from 'lucide-react'
import type { ReactNode } from 'react'
import { Link } from 'react-router'

import { cn } from '../components/cn'
import { focusRing } from '../components/ui/styles'
import { SignInButton } from './auth/UserMenu'
import { GUIDE_URL } from './guide'
import { ThemeToggle } from './ThemeToggle'
import { Wordmark } from './Wordmark'

/** PathCreators lives at its own address and links back to Pathfinder (D-13). */
export const PATHFINDER_URL = 'https://pathfinder.faithtech.com'
export const BUILD_STORY_URL = '/how-this-was-built'
export const PRIVACY_URL = '/privacy'
export const MAIN_CONTENT_ID = 'main-content'

const quietLink = cn(
  'inline-flex min-h-10 items-center gap-1 rounded-md px-2.5 text-sm text-muted-foreground transition-colors hover:bg-hover hover:text-foreground',
  focusRing,
)

export interface PublicLayoutProps {
  children: ReactNode
  /**
   * Put the page in the usual centred column (default). `false` for a page that lays out its own
   * full-width bands (the landing page).
   */
  contained?: boolean
  /** Rendered in the banner, outside main (the shell's `RouteAnnouncer`). */
  announcer?: ReactNode
  /** Replaces the top bar's right side (an auth page may want only the theme switch). */
  topBarEnd?: ReactNode
  /** Leave out the footer (a focused flow such as sign-in). */
  footer?: boolean
  mainId?: string
}

/**
 * The layout for signed-out pages: a slim sticky top bar (wordmark, Guide, "How it was built",
 * Pathfinder, theme, Sign in), the page, and a small footer. Exported for pages that need their
 * own frame (the auth pages' `AuthLayout` can wrap its card in it, or use `footer={false}`).
 *
 * Landmarks: the top bar is the banner with a navigation named "Main", the page is `main` (the
 * skip link's target), the footer is the contentinfo.
 */
export function PublicLayout({
  children,
  contained = true,
  announcer,
  topBarEnd,
  footer = true,
  mainId = MAIN_CONTENT_ID,
}: PublicLayoutProps) {
  return (
    <div
      data-slot="public-layout"
      className="flex min-h-dvh flex-col bg-background text-foreground"
    >
      <a
        href={`#${mainId}`}
        className={cn(
          'sr-only rounded-md bg-accent px-4 py-2 text-sm font-medium text-accent-foreground',
          'focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-60',
          focusRing,
        )}
      >
        Skip to main content
      </a>
      <header className="sticky top-0 z-40 border-b bg-background/85 backdrop-blur-md">
        <div className="mx-auto flex h-14 w-full max-w-page items-center gap-2 px-4 sm:px-(--page-padding)">
          <Wordmark />
          <div className="ml-auto flex items-center gap-1">
            {topBarEnd ?? (
              <>
                <nav aria-label="Main" className="flex items-center gap-1">
                  {/* Below 360px it is in the footer only, so the top bar still fits. */}
                  <a href={GUIDE_URL} className={cn(quietLink, 'max-[360px]:hidden')}>
                    Guide
                  </a>
                  <Link to={BUILD_STORY_URL} className={cn(quietLink, 'max-sm:hidden')}>
                    How it was built
                  </Link>
                  <a href={PATHFINDER_URL} className={cn(quietLink, 'max-md:hidden')}>
                    Pathfinder
                    <ArrowUpRightIcon className="size-4" aria-hidden="true" />
                  </a>
                </nav>
                <ThemeToggle />
                <SignInButton className="ml-1" />
              </>
            )}
          </div>
        </div>
        {announcer}
      </header>

      <main
        id={mainId}
        tabIndex={-1}
        className={cn(
          'flex-1 outline-none',
          contained && 'mx-auto w-full max-w-page px-4 py-8 sm:px-(--page-padding) sm:py-12',
        )}
      >
        {children}
      </main>

      {footer && <SiteFooter />}
    </div>
  )
}

/** The small footer on public pages: what this is, and where else to go. */
export function SiteFooter() {
  return (
    <footer className="border-t">
      <div className="mx-auto flex w-full max-w-page flex-col gap-4 px-4 py-8 sm:flex-row sm:items-center sm:justify-between sm:px-(--page-padding)">
        <div className="grid gap-1">
          <span className="font-display text-sm font-medium text-foreground">PathCreators</span>
          <span className="text-sm text-muted-foreground">
            The toolbox for FaithTech build nights. Part of FaithTech Create.
          </span>
        </div>
        <nav aria-label="Footer">
          <ul className="-mx-2.5 flex flex-wrap items-center gap-x-1">
            <li>
              <a href={GUIDE_URL} className={quietLink}>
                Guide
              </a>
            </li>
            <li>
              <a href={PATHFINDER_URL} className={quietLink}>
                FaithTech Pathfinder
                <ArrowUpRightIcon className="size-4" aria-hidden="true" />
              </a>
            </li>
            <li>
              <Link to={BUILD_STORY_URL} className={quietLink}>
                How it was built
              </Link>
            </li>
            <li>
              <Link to={PRIVACY_URL} className={quietLink}>
                Privacy
              </Link>
            </li>
          </ul>
        </nav>
      </div>
    </footer>
  )
}
