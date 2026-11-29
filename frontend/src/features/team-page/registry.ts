import type { ComponentType } from 'react'

import { collectEntries, type CollectOptions } from '../../lib/registry'
import type { Team } from '../teams/api'

/**
 * Team-page section extension point.
 *
 * A story adds a section by adding ONE file, `sections/<name>.tsx`, that exports
 * `section: TeamPageSection`. It appears on every team page, sorted by `order` then `id`.
 * Nothing else is edited. Example:
 *
 *   export const section: TeamPageSection = {
 *     id: 'install-claude', title: 'Install Claude Code', order: 30, Component: InstallClaude,
 *     visible: (team) => team.members.some((m) => m.user_id === team.my_user_id && m.is_builder),
 *   }
 *
 * `visible` (optional) hides the whole section, heading included, from people it isn't for.
 * The section reads the team itself with `useTeam(teamId)` from `features/teams/api`: the page
 * has already loaded it, so that is a cache read, not a second request.
 */
export interface TeamPageSectionProps {
  teamId: string
}

export interface TeamPageSection {
  id: string
  title: string
  order: number
  Component: ComponentType<TeamPageSectionProps>
  /** Show the section to this person for this team? Omit to show it to everyone. */
  visible?: (team: Team) => boolean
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
