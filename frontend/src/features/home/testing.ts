/** Test fixtures for the home page and the shell's role label. Not used by the app. */
import type { Schemas } from '../../api/client'
import type { Reply } from '../../app/auth/testing'

const HOUR = 3_600_000

/** An event in the right phase relative to now. */
export function eventTimes(phase: 'live' | 'upcoming' | 'past') {
  const now = Date.now()
  const start =
    phase === 'live' ? now - 2 * HOUR : phase === 'upcoming' ? now + 72 * HOUR : now - 96 * HOUR
  return {
    starts_at: new Date(start).toISOString(),
    ends_at: new Date(start + 6 * HOUR).toISOString(),
  }
}

type Phase = 'live' | 'upcoming' | 'past'

/** The current team as `GET /api/me/home` returns it: a leader and builder on a live team. */
export function homeTeam(
  overrides: Partial<Schemas['HomeTeamOut']> & { phase?: Phase } = {},
): Schemas['HomeTeamOut'] {
  const { phase = 'live', ...rest } = overrides
  const times = eventTimes(phase)
  const now = Date.now()
  return {
    id: 'team-1',
    name: 'Lamplight',
    status: 'approved',
    my_role: 'leader',
    is_builder: true,
    event: {
      id: 'ev-1',
      name: 'Beirut Build Night',
      timezone: 'Asia/Beirut',
      ...times,
      window_opens_at: times.starts_at,
      window_closes_at: times.ends_at,
    },
    event_phase: phase,
    my_intake: { status: 'complete', step: 4, steps: 4, next_field: null, editable: false },
    next_action: {
      kind: 'connect_creator',
      label: 'Connect Creator on your laptop',
      href: '/teams/team-1#section-install-claude',
    },
    status_strip: {
      deploy: {
        state: 'live',
        app_url: 'https://lamplight.beirut.apps.example.org',
        finished_at: new Date(now - HOUR).toISOString(),
      },
      environment: { state: 'ready', ready: true },
      ai: {
        status: 'near_limit',
        percent_used: 85,
        limiting: 'budget',
        limiting_label: "your team's AI budget",
        budget_percent_used: 85,
        message: 'Your team has used 85% of its AI budget.',
      },
      window: {
        state: 'open',
        opens_at: new Date(now - HOUR).toISOString(),
        closes_at: new Date(now + 3 * HOUR).toISOString(),
      },
    },
    ...rest,
  }
}

/** A pending team before its event: intake not started, nothing set up yet. */
export function pendingTeam(): Schemas['HomeTeamOut'] {
  const team = homeTeam({ phase: 'upcoming', status: 'pending' })
  return {
    ...team,
    my_intake: {
      status: 'not_started',
      step: 1,
      steps: 4,
      next_field: 'skill_level',
      editable: true,
    },
    next_action: { kind: 'start_intake', label: 'Start your intake', href: '/teams/team-1/intake' },
    status_strip: {
      deploy: { state: 'never_deployed', app_url: null, finished_at: null },
      environment: { state: 'not_approved', ready: false },
      ai: {
        status: 'not_set_up',
        percent_used: 0,
        limiting: null,
        limiting_label: null,
        budget_percent_used: 0,
        message: 'Your AI budget is set when your team is approved.',
      },
      window: {
        state: 'not_open',
        opens_at: team.event.window_opens_at,
        closes_at: team.event.window_closes_at,
      },
    },
  }
}

function roleOf(team: Schemas['HomeTeamOut'] | null): Schemas['HomeOut']['role'] {
  if (!team) return 'newcomer'
  if (team.my_role === 'leader') return 'leader'
  return team.is_builder ? 'builder' : 'participant'
}

export function managedEvent(
  id: string,
  name: string,
  phase: Phase,
  attention: { pending_approvals?: number; open_help_requests?: number } = {},
): Schemas['HomeManagedEventOut'] {
  const times = eventTimes(phase)
  const pending = attention.pending_approvals ?? 0
  const help = attention.open_help_requests ?? 0
  return {
    id,
    name,
    timezone: 'Asia/Beirut',
    ...times,
    window_closes_at: times.ends_at,
    phase,
    status: phase === 'live' ? 'open' : phase === 'upcoming' ? 'upcoming' : 'ended',
    counts: {
      teams: { pending, approved: 4, rejected: 0, withdrawn: 0 },
      members: 14,
      builders: 6,
      attention: {
        pending_approvals: pending,
        open_help_requests: help,
        unassigned_help_requests: help,
        total: pending + help,
      },
    },
    href: `/events/${id}`,
  }
}

type Handler = () => Reply

/** `stubApi` routes for someone on a team (a leader on a live, approved team by default). */
export function leaderHome(
  team: Schemas['HomeTeamOut'] | null = homeTeam(),
): Record<string, Handler> {
  const body: Schemas['HomeOut'] = {
    role: roleOf(team),
    team,
    other_teams: 0,
    managed_events: null,
  }
  return { 'GET /api/me/home': () => ({ body }) }
}

/** `stubApi` routes for a manager of a live event (2 to approve, 3 open help, 1 alert) and a past one. */
export function managerHome(): Record<string, Handler> {
  const body: Schemas['HomeOut'] = {
    role: 'manager',
    team: null,
    other_teams: 0,
    managed_events: [
      managedEvent('ev-live', 'Beirut Build Night', 'live', {
        pending_approvals: 2,
        open_help_requests: 3,
      }),
      managedEvent('ev-past', 'Nairobi Build Night', 'past'),
    ],
  }
  return {
    'GET /api/me/home': () => ({ body }),
    'GET /api/alerts/events/ev-live': () => ({
      body: { event_id: 'ev-live', alerts: [{ id: 'a1', active: true }] },
    }),
  }
}
