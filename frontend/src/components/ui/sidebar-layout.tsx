import { ChevronsUpDownIcon, MenuIcon, PanelLeftCloseIcon, PanelLeftOpenIcon } from 'lucide-react'
import { useRef, useState, type ReactNode } from 'react'
import { NavLink, useMatch } from 'react-router'

import { cn } from '../cn'
import { Avatar } from './avatar'
import { Button } from './button'
import { DropdownMenu, DropdownMenuContent, DropdownMenuTrigger } from './dropdown-menu'
import { Sheet, SheetContent, SheetDescription, SheetTitle, SheetTrigger } from './sheet'
import { focusRing } from './styles'
import { Tooltip } from './tooltip'

export interface SidebarItem {
  to: string
  label: string
  /** A Lucide icon. Needed for the collapsed rail (it shows the icon with a tooltip). */
  icon?: ReactNode
  /** Match the path exactly (an index route such as `/console`). */
  end?: boolean
  /** A count or a small badge after the label. */
  badge?: ReactNode
  /** Sub-pages, listed under the item while you are inside it (`/console/*`, `/admin/*`). */
  children?: Omit<SidebarItem, 'children' | 'icon'>[]
}

export interface SidebarGroup {
  /** A small heading over the group ("Manage"); leave out for the first group. */
  label?: string
  items: SidebarItem[]
}

export interface SidebarAccount {
  name: string
  /** A second line: the email or the role ("FaithTech admin"). */
  detail?: string
  avatarSrc?: string | null
  /** The account menu's items: `DropdownMenuItem`s (Account, Theme, Sign out). */
  menu: ReactNode
}

export interface SidebarLayoutProps {
  /** The wordmark, as a link home. Shown at the top of the sidebar and in the phone top bar. */
  brand: ReactNode
  /** The same brand without a link, for the collapsed rail (the mark tile only). */
  brandCollapsed?: ReactNode
  groups: SidebarGroup[]
  account?: SidebarAccount
  /** Under the nav, above the account (a theme toggle, "Pathfinder ↗"). */
  sidebarFooter?: ReactNode
  /** Right side of the phone top bar (e.g. the theme toggle). */
  topBarEnd?: ReactNode
  /** The page. Put a `PageHeader` at its top. */
  children: ReactNode
  /** The main region's id (the skip link's target). */
  mainId?: string
  /** Rendered in the banner, outside `main` (the shell's `RouteAnnouncer`). */
  announcer?: ReactNode
  /** The navigation landmark's name. Keep "Main" in the app. */
  navLabel?: string
  /** Remember the collapsed state under this key (per browser). */
  storageKey?: string
  defaultCollapsed?: boolean
  /**
   * Gallery only: draw the shell inside a box instead of the page, as `desktop` or `phone`,
   * without page landmarks (no banner, main or skip link).
   */
  preview?: 'desktop' | 'phone'
  className?: string
}

const STORAGE_PREFIX = 'pathcreators-sidebar-collapsed:'

function readCollapsed(key: string, fallback: boolean): boolean {
  try {
    const stored = localStorage.getItem(STORAGE_PREFIX + key)
    return stored === null ? fallback : stored === '1'
  } catch {
    return fallback
  }
}

function itemClass({ isActive, collapsed }: { isActive: boolean; collapsed?: boolean }) {
  return cn(
    'group/item relative flex min-h-9 items-center gap-3 rounded-md px-2.5 text-sm transition-colors [&_svg]:size-4 [&_svg]:shrink-0',
    isActive
      ? 'bg-hover font-medium text-foreground [&_svg]:text-foreground'
      : 'text-muted-foreground hover:bg-hover hover:text-foreground',
    // The brand marker: a short yellow bar on the active item (both themes).
    isActive &&
      'before:absolute before:top-2 before:bottom-2 before:-left-3 before:w-0.75 before:rounded-r-full before:bg-accent',
    collapsed && 'justify-center px-0 before:-left-2',
    focusRing,
    'focus-visible:ring-offset-sidebar',
  )
}

function NavItem({
  item,
  collapsed,
  onNavigate,
}: {
  item: SidebarItem
  collapsed: boolean
  onNavigate?: () => void
}) {
  // Sub-items show while you are anywhere inside the item's section.
  const inside = useMatch({ path: item.to, end: false })
  const exact = useMatch({ path: item.to, end: true })
  const isActive = Boolean(item.end ? exact : inside)
  // A string className (not NavLink's function): the tooltip's Slot merges class strings only.
  const link = (
    <NavLink
      to={item.to}
      end={item.end}
      onClick={onNavigate}
      className={itemClass({ isActive, collapsed })}
    >
      {item.icon && <span aria-hidden="true">{item.icon}</span>}
      <span className={cn('min-w-0 flex-1 truncate', collapsed && 'sr-only')}>{item.label}</span>
      {!collapsed && item.badge && <span className="ml-auto shrink-0">{item.badge}</span>}
    </NavLink>
  )
  return (
    <li>
      <Tooltip content={item.label} disabled={!collapsed}>
        {link}
      </Tooltip>
      {item.children && inside && !collapsed && (
        <ul className="mt-0.5 mb-1 ml-[1.1rem] grid gap-0.5 border-l pl-3">
          {item.children.map((child) => (
            <li key={child.to}>
              <NavLink
                to={child.to}
                end={child.end}
                onClick={onNavigate}
                className={({ isActive }) =>
                  cn(
                    'flex min-h-8 items-center gap-2 rounded-md px-2 text-sm transition-colors',
                    isActive
                      ? 'font-medium text-foreground'
                      : 'text-muted-foreground hover:bg-hover hover:text-foreground',
                    focusRing,
                    'focus-visible:ring-offset-sidebar',
                  )
                }
              >
                <span className="min-w-0 flex-1 truncate">{child.label}</span>
                {child.badge}
              </NavLink>
            </li>
          ))}
        </ul>
      )}
    </li>
  )
}

function NavGroups({
  groups,
  collapsed,
  label,
  onNavigate,
}: {
  groups: SidebarGroup[]
  collapsed: boolean
  label: string
  onNavigate?: () => void
}) {
  return (
    <nav aria-label={label} className="grid gap-5">
      {groups.map((group, g) => (
        <div key={group.label ?? g} className="grid gap-1">
          {group.label &&
            (collapsed ? (
              <span aria-hidden="true" className="mx-auto my-1 h-px w-6 bg-sidebar-border" />
            ) : (
              <p className="px-2.5 pb-1 text-xs font-medium text-muted-foreground">{group.label}</p>
            ))}
          <ul className="grid gap-0.5">
            {group.items.map((item) => (
              <NavItem key={item.to} item={item} collapsed={collapsed} onNavigate={onNavigate} />
            ))}
          </ul>
        </div>
      ))}
    </nav>
  )
}

function AccountBlock({ account, collapsed }: { account: SidebarAccount; collapsed: boolean }) {
  const trigger = (
    <button
      type="button"
      // Collapsed, only the avatar shows: name it. Expanded, the visible name and role are its name.
      aria-label={collapsed ? `Account: ${account.name}` : undefined}
      className={cn(
        'flex w-full cursor-pointer items-center gap-3 rounded-md p-1.5 text-left transition-colors hover:bg-hover data-[state=open]:bg-hover',
        collapsed && 'justify-center',
        focusRing,
        'focus-visible:ring-offset-sidebar',
      )}
    >
      <Avatar name={account.name} src={account.avatarSrc} size="sm" />
      {!collapsed && (
        <>
          <span className="grid min-w-0 flex-1 leading-tight">
            <span className="truncate text-sm font-medium text-foreground">{account.name}</span>
            {account.detail && <span className="sr-only">, </span>}
            {account.detail && (
              <span className="truncate text-xs text-muted-foreground">{account.detail}</span>
            )}
          </span>
          <ChevronsUpDownIcon
            aria-hidden="true"
            className="size-4 shrink-0 text-muted-foreground"
          />
        </>
      )}
    </button>
  )
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>{trigger}</DropdownMenuTrigger>
      <DropdownMenuContent side={collapsed ? 'right' : 'top'} align="start" className="w-60">
        {account.menu}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

/**
 * The signed-in app's shell (owner decision: a left sidebar, not a top navbar).
 *
 * - From `lg` (1024px): a fixed 256px sidebar with the wordmark, the role-aware nav groups (icon
 *   and label; the active item has the yellow brand marker), sub-items for the section you are
 *   in, and the account block (avatar, name, role, with a menu) at the bottom. It collapses to a
 *   64px icon rail with tooltips; the choice is remembered in this browser.
 * - Below `lg`: a slim sticky top bar (menu button, wordmark) that opens the same nav in a Sheet
 *   from the left.
 * - Landmarks: the sidebar and top bar are the banner, the nav is named "Main", the page is
 *   `main` (the skip link's target), and `announcer` sits in the banner, outside main.
 *
 * Public pages (sign-in, invites, the landing page) don't use it.
 */
export function SidebarLayout({
  brand,
  brandCollapsed,
  groups,
  account,
  sidebarFooter,
  topBarEnd,
  children,
  mainId = 'main-content',
  announcer,
  navLabel = 'Main',
  storageKey = 'app',
  defaultCollapsed = false,
  preview,
  className,
}: SidebarLayoutProps) {
  const [collapsed, setCollapsed] = useState(() =>
    preview ? defaultCollapsed : readCollapsed(storageKey, defaultCollapsed),
  )
  const [sheetOpen, setSheetOpen] = useState(false)
  const navigated = useRef(false)
  const toggle = () => {
    const next = !collapsed
    setCollapsed(next)
    if (preview) return
    try {
      localStorage.setItem(STORAGE_PREFIX + storageKey, next ? '1' : '0')
    } catch {
      // Private mode: the choice just isn't remembered.
    }
  }

  // In the gallery the shell sits in a box: absolute instead of fixed, no page landmarks.
  const inBox = preview !== undefined
  const showSidebar =
    preview === 'phone' ? 'hidden' : preview === 'desktop' ? 'flex' : 'hidden lg:flex'
  const showTopBar =
    preview === 'desktop' ? 'hidden' : preview === 'phone' ? 'flex' : 'flex lg:hidden'
  const padClass =
    preview === 'phone'
      ? ''
      : preview === 'desktop'
        ? collapsed
          ? 'pl-16'
          : 'pl-64'
        : collapsed
          ? 'lg:pl-16'
          : 'lg:pl-64'

  const Banner = inBox ? 'div' : 'header'
  const Main = inBox ? 'div' : 'main'
  const CollapseIcon = collapsed ? PanelLeftOpenIcon : PanelLeftCloseIcon

  return (
    <div
      data-slot="sidebar-layout"
      data-collapsed={collapsed || undefined}
      className={cn(
        'min-h-dvh bg-background text-foreground',
        inBox && 'relative min-h-0 overflow-hidden',
        className,
      )}
    >
      {!inBox && (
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
      )}

      <Banner>
        {/* Desktop sidebar */}
        <div
          data-slot="sidebar"
          className={cn(
            showSidebar,
            inBox ? 'absolute' : 'fixed',
            'inset-y-0 left-0 z-40 flex-col border-r border-sidebar-border bg-sidebar transition-[width] duration-200 ease-(--ease-standard)',
            collapsed ? 'w-16' : 'w-64',
          )}
        >
          <div
            className={cn(
              'flex h-14 shrink-0 items-center gap-2 px-4',
              collapsed && 'justify-center px-0',
            )}
          >
            {collapsed ? (brandCollapsed ?? brand) : brand}
          </div>
          <div className={cn('flex-1 overflow-y-auto px-3 py-2', collapsed && 'px-2')}>
            <NavGroups groups={groups} collapsed={collapsed} label={navLabel} />
          </div>
          <div className={cn('grid gap-1 border-t border-sidebar-border p-3', collapsed && 'p-2')}>
            {sidebarFooter && (
              <div className={cn('flex items-center gap-1', collapsed && 'flex-col')}>
                {sidebarFooter}
              </div>
            )}
            <Tooltip content={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}>
              <button
                type="button"
                onClick={toggle}
                aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
                className={cn(
                  'flex min-h-9 w-full cursor-pointer items-center gap-3 rounded-md px-2.5 text-sm text-muted-foreground transition-colors hover:bg-hover hover:text-foreground [&_svg]:size-4',
                  collapsed && 'justify-center px-0',
                  focusRing,
                  'focus-visible:ring-offset-sidebar',
                )}
              >
                <CollapseIcon aria-hidden="true" />
                {!collapsed && <span>Collapse</span>}
              </button>
            </Tooltip>
            {account && <AccountBlock account={account} collapsed={collapsed} />}
          </div>
        </div>

        {/* Tablet and phone top bar, and the nav sheet its menu button opens */}
        <Sheet open={sheetOpen} onOpenChange={setSheetOpen}>
          <div
            data-slot="top-bar"
            className={cn(
              showTopBar,
              inBox ? 'relative' : 'sticky top-0',
              'z-40 h-14 items-center gap-2 border-b bg-background/85 px-2 backdrop-blur-md sm:px-4',
            )}
          >
            {/* The sheet's own trigger, so closing it (Escape, ✕, the scrim) puts focus back on
              this button (WCAG 2.4.3). It sets aria-expanded and aria-controls itself. */}
            <SheetTrigger asChild>
              <Button variant="ghost" size="icon" aria-label="Open menu">
                <MenuIcon aria-hidden="true" />
              </Button>
            </SheetTrigger>
            <div className="min-w-0 flex-1">{brand}</div>
            {topBarEnd && <div className="flex items-center gap-1">{topBarEnd}</div>}
          </div>
          <SheetContent
            side="left"
            size="sm"
            className="bg-sidebar"
            closeLabel="Close menu"
            onCloseAutoFocus={(event) => {
              // Closed by following a link: the new page takes focus (the route announcer), so
              // don't pull it back to the menu button.
              if (!navigated.current) return
              navigated.current = false
              event.preventDefault()
            }}
          >
            <SheetTitle className="sr-only">Menu</SheetTitle>
            <SheetDescription className="sr-only">The pages you can go to.</SheetDescription>
            <div className="flex h-14 shrink-0 items-center px-4 pr-14">{brand}</div>
            <div className="flex-1 overflow-y-auto px-3 py-2">
              <NavGroups
                groups={groups}
                collapsed={false}
                label={navLabel}
                onNavigate={() => {
                  navigated.current = true
                  setSheetOpen(false)
                }}
              />
            </div>
            {(sidebarFooter ?? account) && (
              <div className="grid gap-1 border-t border-sidebar-border p-3 pb-[max(0.75rem,env(safe-area-inset-bottom))]">
                {sidebarFooter && <div className="flex items-center gap-1">{sidebarFooter}</div>}
                {account && <AccountBlock account={account} collapsed={false} />}
              </div>
            )}
          </SheetContent>
        </Sheet>
        {announcer}
      </Banner>

      <Main
        {...(inBox ? {} : { id: mainId, tabIndex: -1 })}
        className={cn('min-w-0 outline-none transition-[padding] duration-200', padClass)}
      >
        <div className="mx-auto w-full max-w-page px-4 py-6 sm:px-(--page-padding) sm:py-8">
          {children}
        </div>
      </Main>
    </div>
  )
}
