import type { ComponentType } from 'react'

import { collectEntries, type CollectOptions } from '../../lib/registry'
import type { Team } from '../teams/api'

/**
 * Team-page section extension point.
 *
 * A story adds a section by adding ONE file, `sections/<name>.tsx`, that exports
 * `section: TeamPageSection`. It appears on every team page, in its tab, sorted by `order`
 * then `id`. Nothing else is edited. Example:
 *
 *   export const section: TeamPageSection = {
 *     id: 'install-claude', title: 'Install Creator', tab: 'build', order: 30,
 *     Component: InstallClaude,
 *     visible: (team) => team.members.some((m) => m.user_id === team.my_user_id && m.is_builder),
 *   }
 *
 * `visible` (optional) hides the whole section, heading included, from people it isn't for.
 * The section reads the team itself with `useTeam(teamId)` from `features/teams/api`: the page
 * has already loaded it, so that is a cache read, not a second request.
 *
 * `tab` puts the section in one of the page's tabs (`layout/arrange.ts`): Overview, Build,
 * Ideas, Team, Help and, for the leader, Settings. The tabs are ordered for the person reading
 * (a participant sees Ideas before Build, a builder Build first, the leader Team first); a tab
 * with no section for this person isn't shown. Within a tab, sections sort by `order`, or by
 * `orderFor[role]` when that is set. Each section's heading has the id `section-<id>`, which
 * other sections link to with `layout/SectionLink` (it opens the right tab first).
 */
export interface TeamPageSectionProps {
  teamId: string
}

/** The page's tabs, in no particular order (the order depends on the reader's role). */
export type TeamPageTab = 'overview' | 'build' | 'ideas' | 'team' | 'help' | 'settings'

/** Whom the page is arranged for: the leader (or an event manager looking in), a builder, or a
 * participant. */
export type TeamPageRole = 'leader' | 'builder' | 'participant'

export interface TeamPageSection {
  id: string
  title: string
  /**
   * The words of a link to this section from elsewhere on the page, as a whole sentence so it
   * translates ("Go to your app"). Without it, links read as the title.
   */
  linkLabel?: string
  order: number
  Component: ComponentType<TeamPageSectionProps>
  /** Show the section to this person for this team? Omit to show it to everyone. */
  visible?: (team: Team) => boolean
  /** Which tab the section is in. */
  tab: TeamPageTab
  /**
   * `side` puts the section in the tab's narrow right-hand column on wide screens (status and
   * reference: the AI budget, the repository); it comes after the main column on phones.
   */
  column?: 'main' | 'side'
  /** A different `order` within the tab for one role. */
  orderFor?: Partial<Record<TeamPageRole, number>>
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
