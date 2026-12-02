import type { InvitePreview, Team, TeamSummary } from './api'

/**
 * Fields the API adds for the redesign (X-10, branch ux/backend-apis). Until that merges the
 * generated types don't have them, so they are read here, as optional, in one place.
 * TODO(api): once merged, read them straight off `TeamSummary` / `InvitePreview` and delete this.
 */
export interface NextAction {
  kind:
    | 'start_intake'
    | 'continue_intake'
    | 'await_approval'
    | 'see_decision'
    | 'connect_creator'
    | 'open_team'
    | 'get_ready'
    | 'view_team'
  label: string
  href: string
}

export interface IntakeProgress {
  status: 'not_started' | 'in_progress' | 'complete'
  editable: boolean
  step: number
  steps: number
  next_field: string | null
}

export interface MemberInitials {
  initials: string
  is_leader: boolean
}

export function nextActionOf(team: TeamSummary): NextAction | null {
  return (team as TeamSummary & { next_action?: NextAction | null }).next_action ?? null
}

export function intakeOf(team: TeamSummary): IntakeProgress | null {
  return (team as TeamSummary & { my_intake?: IntakeProgress | null }).my_intake ?? null
}

export function inviteTeamStatus(invite: InvitePreview): Team['status'] | null {
  return (invite as InvitePreview & { team_status?: Team['status'] | null }).team_status ?? null
}

export function inviteAvatars(invite: InvitePreview): MemberInitials[] {
  return (
    (invite as InvitePreview & { member_avatars?: MemberInitials[] | null }).member_avatars ?? []
  )
}
