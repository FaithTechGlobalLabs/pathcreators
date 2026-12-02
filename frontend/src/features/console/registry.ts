import type { ComponentType } from 'react'

import { collectEntries, type CollectOptions } from '../../lib/registry'
import type { ConsoleSectionId } from './sections'

/**
 * Console panel extension point.
 *
 * A story adds a panel by adding ONE file, `panels/<name>.tsx` (or `overview/<name>.tsx` for the
 * console's own sections), that exports `panel: ConsolePanel`. Each panel belongs to one of the
 * console's sections (`sections.ts`): a section is its own page at `/console/<path>`, and shows
 * its panels in `order`. Most sections have exactly one panel.
 *
 * Panels read the event chosen in the page header with `useConsoleEvent()` (`layout/
 * console-event`): the layout only renders them once that event has loaded, so `event` is set.
 */
export interface ConsolePanel {
  id: string
  /**
   * The panel's own heading, shown only when a section has more than one panel. A section's
   * title is its page title.
   */
  title: string
  order: number
  section: ConsoleSectionId
  Component: ComponentType
  /** Buttons for the page header (right side, before the event picker), e.g. "Close AI access". */
  Actions?: ComponentType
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

export function panelsFor(section: ConsoleSectionId, panels = consolePanels): ConsolePanel[] {
  return panels.filter((p) => p.section === section)
}
