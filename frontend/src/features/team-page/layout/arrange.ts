import type { Team } from '../../teams/api'
import type { TeamPageRole, TeamPageSection, TeamPageTab } from '../registry'

/** What each tab is called. */
export const TAB_LABELS: Record<TeamPageTab, string> = {
  overview: 'Overview',
  build: 'Build',
  ideas: 'Ideas',
  team: 'Team',
  help: 'Help',
  settings: 'Settings',
}

/**
 * The tabs in the order each role needs them. Everyone starts on the Overview (the next step,
 * the team's status, the checklist). Then the leader gets the team ready (Team), a builder goes
 * to the code (Build), a participant to the brainstorming board and inspiration (Ideas). Help,
 * then the leader's settings (withdraw), always come last.
 */
export const TAB_ORDER: Record<TeamPageRole, TeamPageTab[]> = {
  leader: ['overview', 'team', 'build', 'ideas', 'help', 'settings'],
  builder: ['overview', 'build', 'ideas', 'team', 'help', 'settings'],
  participant: ['overview', 'ideas', 'team', 'build', 'help', 'settings'],
}

/** Every tab name, for the address (`?tab=`). */
export const ALL_TABS: readonly TeamPageTab[] = TAB_ORDER.leader

/** Whom to arrange the page for. A leader who builds is arranged as the leader; an event manager
 * looking in (`viewer`) sees the leader's arrangement. */
export function roleOf(team: Team): TeamPageRole {
  if (team.my_role !== 'member') return 'leader'
  const me = team.members.find((m) => m.user_id === team.my_user_id)
  return me?.is_builder ? 'builder' : 'participant'
}

export interface ArrangedTab {
  tab: TeamPageTab
  label: string
  sections: TeamPageSection[]
}

/**
 * The tabs this person sees, each with its sections in order. The Overview is always there
 * (it carries the next step and the status even when no section is in it); other tabs only
 * when they hold a section for this person.
 */
export function arrangeTabs(sections: TeamPageSection[], team: Team): ArrangedTab[] {
  const role = roleOf(team)
  const visible = sections.filter((s) => s.visible?.(team) ?? true)
  const orderOf = (s: TeamPageSection) => s.orderFor?.[role] ?? s.order
  return TAB_ORDER[role]
    .map((tab) => ({
      tab,
      label: TAB_LABELS[tab],
      sections: visible
        .filter((s) => s.tab === tab)
        .sort((a, b) => orderOf(a) - orderOf(b) || a.id.localeCompare(b.id)),
    }))
    .filter((t) => t.tab === 'overview' || t.sections.length > 0)
}

/** The id of a section's heading, which links point at. */
export function sectionHeadingId(sectionId: string): string {
  return `section-${sectionId}`
}
