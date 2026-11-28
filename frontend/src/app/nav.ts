import { collectEntries, type CollectOptions } from '../lib/registry'

/**
 * Main-navigation extension point.
 *
 * A feature that wants a link in the header adds `src/features/<feature>/nav.ts` exporting
 * `nav: NavItem` (or `NavItem[]`). The files are picked up with `import.meta.glob`, so the app
 * shell is never edited. Example:
 *
 *   // src/features/events/nav.ts
 *   import type { NavItem } from '../../app/nav'
 *   export const nav: NavItem = { id: 'events', label: 'Events', to: '/events', order: 20 }
 *
 * Use `import type` so the feature file does not import the shell at runtime. Leave gaps in
 * `order` (10, 20, 30) so others can slot in.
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
}

export interface NavModule {
  nav?: NavItem | NavItem[]
}

export function collectNavItems(
  modules: Record<string, NavModule>,
  options?: CollectOptions,
): NavItem[] {
  return collectEntries<NavItem>(modules, 'nav', 'Nav item', options)
}

const modules = import.meta.glob<NavModule>('../features/*/nav.{ts,tsx}', { eager: true })

export const navItems: NavItem[] = collectNavItems(modules)
