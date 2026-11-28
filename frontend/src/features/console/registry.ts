import type { ComponentType } from 'react'

import { collectEntries, type CollectOptions } from '../../lib/registry'

/**
 * Console panel extension point.
 *
 * A story adds a panel by adding ONE file, `panels/<name>.tsx`, that exports
 * `panel: ConsolePanel`. Panels are shown on the event manager console sorted by `order`
 * then `id`. Nothing else is edited.
 */
export interface ConsolePanel {
  id: string
  title: string
  order: number
  Component: ComponentType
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
  ['./panels/*.tsx', '!./panels/*.test.tsx', '!./panels/_*.tsx'],
  {
    eager: true,
  },
)

export const consolePanels: ConsolePanel[] = collectPanels(modules)
