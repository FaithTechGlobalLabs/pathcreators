import type { ComponentType, ReactNode } from 'react'

import { collectEntries, type CollectOptions } from '../lib/registry'

/**
 * Main-navigation extension point.
 *
 * A feature that wants a link in the sidebar adds `src/features/<feature>/nav.ts` exporting
 * `nav: NavItem` (or `NavItem[]`). The files are picked up with `import.meta.glob`, so the app
 * shell is never edited. Example:
 *
 *   // src/features/events/nav.ts
 *   import { CalendarIcon } from 'lucide-react'
 *   import type { NavItem } from '../../app/nav'
 *   export const nav: NavItem = {
 *     id: 'events', label: 'Events', to: '/events', order: 40,
 *     icon: CalendarIcon, group: 'manage', roles: ['event-manager'],
 *   }
 *
 * Use `import type` for the shell's types so the feature file does not import the shell at
 * runtime. Leave gaps in `order` (10, 20, 30) so others can slot in.
 */
export interface NavItem {
  id: string
  label: string
  /** Absolute path, e.g. `/events`. */
  to: string
  order: number
  /** Active only on an exact match (use for `/`). */
  end?: boolean
  /**
   * Who may see the item, e.g. `['event-manager']` (admins see everything). The page it points
   * at is closed to everyone else too (`auth/guards.tsx`). Omit for items everyone sees.
   */
  roles?: readonly string[]
  /** `roles` only decide who sees the link; the page keeps its own rules (the dev gallery). */
  linkOnly?: boolean
  /** A Lucide icon component (`HomeIcon`), shown before the label and alone on the rail. */
  icon?: ComponentType<{ className?: string }>
  /** Which sidebar group it sits in (default `main`). */
  group?: NavGroupId
  /**
   * A hook for a small count after the label (the console's "needs you" count). It runs in its
   * own component, so it may use queries. Return null for no badge.
   */
  useBadge?: () => ReactNode
  /** Sub-pages, listed under the item while you are inside its section. */
  children?: NavChild[]
}

export interface NavChild {
  label: string
  to: string
  end?: boolean
  useBadge?: () => ReactNode
}

/** The sidebar's groups, in order: everyone's pages, then managing events, then admin. */
export const NAV_GROUPS = [
  { id: 'main', label: undefined },
  { id: 'manage', label: 'Manage' },
  { id: 'admin', label: 'Admin' },
] as const

export type NavGroupId = (typeof NAV_GROUPS)[number]['id']

export interface NavModule {
  nav?: NavItem | NavItem[]
}

export function collectNavItems(
  modules: Record<string, NavModule>,
  options?: CollectOptions,
): NavItem[] {
  return collectEntries<NavItem>(modules, 'nav', 'Nav item', options)
}

/** Items into their groups, in group order; empty groups are left out. */
export function groupNavItems(
  items: readonly NavItem[],
): { id: NavGroupId; label?: string; items: NavItem[] }[] {
  return NAV_GROUPS.map(({ id, label }) => ({
    id,
    label,
    items: items.filter((item) => (item.group ?? 'main') === id),
  })).filter((group) => group.items.length > 0)
}

const modules = import.meta.glob<NavModule>('../features/*/nav.{ts,tsx}', { eager: true })

export const navItems: NavItem[] = collectNavItems(modules)
