import type { Team } from '../../teams/api'
import type { TeamPageGroup, TeamPageRole, TeamPageSection } from '../registry'

/** What each group is called in the page's "On this page" list. */
export const GROUP_LABELS: Record<TeamPageGroup, string> = {
  start: 'Start here',
  team: 'Your team',
  build: 'Build your app',
  ideas: 'Ideas and design',
  more: 'More',
  help: 'Help',
  settings: 'Team settings',
}

/**
 * The groups in the order each role needs them. Everyone starts with the checklist and the
 * quick-start. The leader gets the team ready first (approval, invites, intake); a builder
 * goes to Claude Code and the code; a participant to the brainstorming board and inspiration.
 * Help, then the leader's settings (withdraw), always come last.
 */
export const GROUP_ORDER: Record<TeamPageRole, TeamPageGroup[]> = {
  leader: ['start', 'team', 'build', 'ideas', 'more', 'help', 'settings'],
  builder: ['start', 'build', 'ideas', 'team', 'more', 'help', 'settings'],
  participant: ['start', 'ideas', 'team', 'build', 'more', 'help', 'settings'],
}

/** Whom to arrange the page for. A leader who builds is arranged as the leader; an event manager
 * looking in (`viewer`) sees the leader's arrangement. */
export function roleOf(team: Team): TeamPageRole {
  if (team.my_role !== 'member') return 'leader'
  const me = team.members.find((m) => m.user_id === team.my_user_id)
  return me?.is_builder ? 'builder' : 'participant'
}

export interface ArrangedGroup {
  group: TeamPageGroup
  label: string
  sections: TeamPageSection[]
}

/** The sections this person sees, in their groups, in the order their role needs. */
export function arrangeSections(sections: TeamPageSection[], team: Team): ArrangedGroup[] {
  const role = roleOf(team)
  const visible = sections.filter((s) => s.visible?.(team) ?? true)
  const orderOf = (s: TeamPageSection) => s.orderFor?.[role] ?? s.order
  return GROUP_ORDER[role]
    .map((group) => ({
      group,
      label: GROUP_LABELS[group],
      sections: visible
        .filter((s) => (s.group ?? 'more') === group)
        .sort((a, b) => orderOf(a) - orderOf(b) || a.id.localeCompare(b.id)),
    }))
    .filter((g) => g.sections.length > 0)
}

/** The id of a section's heading, which links and the page's own list point at. */
export function sectionHeadingId(sectionId: string): string {
  return `section-${sectionId}`
}
