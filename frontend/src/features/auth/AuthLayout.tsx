import { ArrowLeftIcon, ArrowUpRightIcon, CheckIcon, MoonIcon, SunIcon } from 'lucide-react'
import { useContext, type ReactNode } from 'react'
import { Link } from 'react-router'

import { MAIN_CONTENT_ID } from '../../app/PublicLayout'
import { cn } from '../../components/cn'
import { Button } from '../../components/ui/button'
import { focusRing } from '../../components/ui/styles'
import { ThemeContext } from '../../theme/context'

/** features/build-story's page (kept as a string: importing it would load that page). */
const BUILD_STORY_PATH = '/how-this-was-built'

const BENEFITS = [
  "Your team's page: who's on it, what's next and where your app is.",
  'Claude Code for your builders, ready when your event opens.',
  'Help from the organisers whenever you get stuck.',
] as const

/** The square arrow tile and the wordmark (FaithTech's arrow-tile motif, not a logo). */
export function BrandMark({ tone = 'default' }: { tone?: 'default' | 'onAccent' }) {
  return (
    <span className="inline-flex items-center gap-2.5">
      <span
        aria-hidden="true"
        className={cn(
          'inline-flex size-7 items-center justify-center rounded-md',
          tone === 'onAccent'
            ? 'bg-accent-foreground text-accent'
            : 'bg-accent text-accent-foreground',
        )}
      >
        <ArrowUpRightIcon className="size-4" strokeWidth={2.5} />
      </span>
      <span
        className={cn(
          'font-display text-lg font-medium tracking-tight',
          tone === 'onAccent' ? 'text-accent-foreground' : 'text-foreground',
        )}
      >
        PathCreators
      </span>
    </span>
  )
}

/** The theme switch, when the page has a theme (the app shell provides it; tests may not). */
function ThemeSwitch() {
  const theme = useContext(ThemeContext)
  if (!theme) return null
  const next = theme.theme === 'dark' ? 'light' : 'dark'
  return (
    <Button
      variant="ghost"
      size="icon"
      onClick={theme.toggleTheme}
      aria-label={`Switch to ${next} theme`}
      title={`Switch to ${next} theme`}
    >
      {theme.theme === 'dark' ? <SunIcon aria-hidden="true" /> : <MoonIcon aria-hidden="true" />}
    </Button>
  )
}

const quietLink = cn(
  'inline-flex min-h-10 items-center gap-1.5 rounded-md text-sm text-muted-foreground transition-colors hover:text-foreground',
  focusRing,
)

/**
 * The signed-out pages (sign-in, the email link, invite links, the account-deleted end screen):
 * a split screen on desktop, with the brand panel (a yellow card on the grid-dot canvas, the
 * promise and three plain benefits) on the left and the form on the right; one column on phones
 * with the wordmark on top. No app navigation: a link back to the landing page instead. The
 * route has `shell: 'none'`, so this layout brings the skip link, `main` (the id the route
 * announcer focuses) and the footer.
 */
export function AuthLayout({
  children,
  footer,
  className,
}: {
  children: ReactNode
  /** Small print under the form; the "How PathCreators was built" link is always there. */
  footer?: ReactNode
  className?: string
}) {
  return (
    <div
      data-slot="auth-layout"
      className="grid min-h-dvh gap-3 bg-background text-foreground lg:grid-cols-[minmax(0,5fr)_minmax(0,6fr)] lg:p-3"
    >
      <a
        href={`#${MAIN_CONTENT_ID}`}
        className={cn(
          'sr-only rounded-md bg-accent px-4 py-2 text-sm font-medium text-accent-foreground',
          'focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-60',
          focusRing,
        )}
      >
        Skip to main content
      </a>
      <BrandPanel />
      <div className="flex min-w-0 flex-col px-4 sm:px-6">
        <header className="flex items-center justify-between gap-3 py-2">
          <Link to="/" className={cn(quietLink, 'lg:hidden')} aria-label="PathCreators home">
            <BrandMark />
          </Link>
          <Link to="/" className={cn(quietLink, 'max-lg:hidden')}>
            <ArrowLeftIcon aria-hidden="true" className="size-4" />
            PathCreators home
          </Link>
          <ThemeSwitch />
        </header>
        <main
          id={MAIN_CONTENT_ID}
          tabIndex={-1}
          className="flex flex-1 justify-center py-8 outline-none sm:py-12 lg:items-center"
        >
          <div
            className={cn(
              'grid w-full max-w-sm grid-cols-[minmax(0,1fr)] content-start gap-6',
              className,
            )}
          >
            {children}
          </div>
        </main>
        <footer className="flex flex-wrap items-center justify-center gap-x-4 gap-y-1 border-t py-4 text-sm text-muted-foreground lg:justify-end lg:border-t-0">
          {footer}
          <Link to={BUILD_STORY_PATH} className={cn(quietLink, 'underline underline-offset-4')}>
            How PathCreators was built
          </Link>
        </footer>
      </div>
    </div>
  )
}

function BrandPanel() {
  return (
    <aside
      aria-label="About PathCreators"
      className="relative isolate hidden overflow-hidden rounded-[0.75rem] border bg-subtle lg:flex lg:flex-col lg:justify-end lg:p-10"
    >
      <div
        aria-hidden="true"
        className="absolute inset-0 -z-10"
        style={{
          backgroundImage: 'radial-gradient(hsl(var(--grid-dot)) 1px, transparent 1px)',
          backgroundSize: 'var(--grid-dot-size) var(--grid-dot-size)',
          backgroundPosition: 'calc(var(--grid-dot-size) / 2) calc(var(--grid-dot-size) / 2)',
          maskImage: 'linear-gradient(to bottom, black 30%, transparent 100%)',
        }}
      />
      <div className="grid max-w-md gap-8 rounded-lg bg-accent p-8 text-accent-foreground shadow-e2">
        <BrandMark tone="onAccent" />
        <p className="type-display text-balance">Build together at FaithTech events.</p>
        <ul className="grid gap-3 text-[0.9375rem] leading-6">
          {BENEFITS.map((benefit) => (
            <li key={benefit} className="flex gap-3">
              <CheckIcon aria-hidden="true" className="mt-1 size-4 shrink-0" strokeWidth={2.5} />
              {benefit}
            </li>
          ))}
        </ul>
      </div>
    </aside>
  )
}

/** The page title and one line under it, as every auth page starts. */
export function AuthHeading({
  title,
  description,
  icon,
}: {
  title: ReactNode
  description?: ReactNode
  /** A Lucide icon in a tile above the title (end screens: done, deleted). */
  icon?: ReactNode
}) {
  return (
    <div className="grid gap-2">
      {icon && (
        <div
          aria-hidden="true"
          className="mb-2 flex size-11 items-center justify-center rounded-lg border bg-subtle text-foreground [&_svg]:size-5"
        >
          {icon}
        </div>
      )}
      <h1 className="type-h1 text-foreground">{title}</h1>
      {description && (
        <p className="text-[0.9375rem] leading-6 text-muted-foreground">{description}</p>
      )}
    </div>
  )
}
