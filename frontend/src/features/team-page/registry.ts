import type { ComponentType } from 'react'

import { collectEntries, type CollectOptions } from '../../lib/registry'

/**
 * Team-page section extension point.
 *
 * A story adds a section by adding ONE file, `sections/<name>.tsx`, that exports
 * `section: TeamPageSection`. It appears on every team page, sorted by `order` then `id`.
 * Nothing else is edited. Example:
 *
 *   export const section: TeamPageSection = {
 *     id: 'install-claude', title: 'Install Claude Code', order: 30, Component: InstallClaude,
 *   }
 */
export interface TeamPageSectionProps {
  teamId: string
}

export interface TeamPageSection {
  id: string
  title: string
  order: number
  Component: ComponentType<TeamPageSectionProps>
}

interface SectionModule {
  section?: TeamPageSection
}

/** See src/lib/registry.ts: `_`-prefixed helper files and files without `section` are skipped. */
export function collectSections(
  modules: Record<string, SectionModule>,
  options?: CollectOptions,
): TeamPageSection[] {
  return collectEntries<TeamPageSection>(modules, 'section', 'Section', options)
}

const modules = import.meta.glob<SectionModule>(
  ['./sections/*.tsx', '!./sections/*.test.tsx', '!./sections/_*.tsx'],
  {
    eager: true,
  },
)

export const teamPageSections: TeamPageSection[] = collectSections(modules)
