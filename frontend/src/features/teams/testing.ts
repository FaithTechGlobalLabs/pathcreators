/** Test fixtures for the teams feature and the team page. Not used by the app. */
import type { InvitePreview, Invites, Member, Team, TeamSummary } from './api'

export const EVENT = {
  id: 'ev-1',
  name: 'Build Night Beirut',
  timezone: 'Asia/Beirut',
  starts_at: '2030-03-10T16:00:00Z',
  ends_at: '2030-03-10T22:00:00Z',
  window_opens_at: '2030-03-10T16:00:00Z',
  window_closes_at: '2030-03-10T22:00:00Z',
  max_team_size: 6,
}

export function makeMember(overrides: Partial<Member> = {}): Member {
  return {
    user_id: 'user-1',
    display_name: 'Maya Cohen',
    initials: 'MC',
    role: 'member',
    is_builder: false,
    joined_at: '2030-01-02T10:00:00Z',
    ...overrides,
  }
}

export const LEADER = makeMember({
  user_id: 'user-lead',
  display_name: 'Lina Haddad',
  role: 'leader',
})
export const MAYA = makeMember({ user_id: 'user-1', display_name: 'Maya Cohen' })
export const DANIEL = makeMember({
  user_id: 'user-2',
  display_name: 'Daniel Saad',
  is_builder: true,
})

/** A pending team of three, seen by its leader (pass `my_user_id`/`my_role` to change). */
export function makeTeam(overrides: Partial<Team> = {}): Team {
  return {
    id: 'team-1',
    name: 'Lamplight',
    status: 'pending',
    event: EVENT,
    leader_user_id: LEADER.user_id,
    members: [LEADER, MAYA, DANIEL],
    my_user_id: LEADER.user_id,
    my_role: 'leader',
    permissions: { manage: true, edit_own_flag: true, leave: false, changes_open: true },
    created_at: '2030-01-01T10:00:00Z',
    withdrawn_at: null,
    ...overrides,
  }
}

/** The same team, seen by Maya, an ordinary member. */
export function memberView(overrides: Partial<Team> = {}): Team {
  return makeTeam({
    my_user_id: MAYA.user_id,
    my_role: 'member',
    permissions: { manage: false, edit_own_flag: true, leave: true, changes_open: true },
    ...overrides,
  })
}

export function makeInvites(overrides: Partial<Invites> = {}): Invites {
  return {
    invites: [
      {
        id: 'inv-1',
        email: 'grace@example.org',
        created_at: '2030-01-03T10:00:00Z',
        expires_at: '2030-01-10T10:00:00Z',
      },
    ],
    join_link: null,
    ...overrides,
  }
}

export function makePreview(overrides: Partial<InvitePreview> = {}): InvitePreview {
  return {
    kind: 'link',
    team_name: 'Lamplight',
    team_status: 'approved',
    leader_name: 'Lina Haddad',
    event: EVENT,
    members: 3,
    full: false,
    member_avatars: [
      { initials: 'LH', is_leader: true },
      { initials: 'MC', is_leader: false },
      { initials: 'DK', is_leader: false },
    ],
    sent_to: null,
    expires_at: '2030-03-10T16:00:00Z',
    ...overrides,
  }
}

/** Lamplight in `GET /api/teams/mine`: pending, before the event, the leader's intake not started. */
export function makeSummary(overrides: Partial<TeamSummary> = {}): TeamSummary {
  return {
    id: 'team-1',
    name: 'Lamplight',
    status: 'pending',
    event: EVENT,
    event_phase: 'upcoming',
    my_role: 'leader',
    is_builder: true,
    my_intake: {
      status: 'not_started',
      step: 1,
      steps: 4,
      next_field: 'skill_level',
      editable: true,
    },
    next_action: {
      kind: 'start_intake',
      label: 'Start your intake',
      href: '/teams/team-1/intake',
    },
    ...overrides,
  }
}
