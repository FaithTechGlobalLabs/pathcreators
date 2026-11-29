import type { ComponentType } from 'react'

import { collectEntries, type CollectOptions } from '../../lib/registry'

/**
 * Console panel extension point.
 *
 * A story adds a panel by adding ONE file, `panels/<name>.tsx`, that exports
 * `panel: ConsolePanel`. Panels are shown on the event manager console sorted by `order`
 * then `id`. Nothing else is edited.
 *
 * The console's own overview sections live in `overview/<name>.tsx` (zone fe-console-shell)
 * and register the same way with `area: 'overview'`: they come first, full width, for the
 * event chosen at the top of the console (`useConsoleEvent()` from `layout/ConsoleEvent`).
 */
export interface ConsolePanel {
  id: string
  title: string
  order: number
  Component: ComponentType
  /** `overview`: full width above the panels (the console's own sections). Default `panels`. */
  area?: 'overview' | 'panels'
  /** A panel that needs room (a list people work through) spans both columns on wide screens. */
  wide?: boolean
}

interface PanelModule {
  panel?: ConsolePanel
}

/** See src/lib/registry.ts: `_`-prefixed helper files and files without `panel` are skipped. */
export function collectPanels(
  modules: Record<string, PanelModule>,
  options?: CollectOptions,
): ConsolePanel[] {
  return collectEntries<ConsolePanel>(modules, 'panel', 'Panel', options)
}

const modules = import.meta.glob<PanelModule>(
  [
    './panels/*.tsx',
    '!./panels/*.test.tsx',
    '!./panels/_*.tsx',
    './overview/*.tsx',
    '!./overview/*.test.tsx',
    '!./overview/_*.tsx',
  ],
  {
    eager: true,
  },
)

export const consolePanels: ConsolePanel[] = collectPanels(modules)
