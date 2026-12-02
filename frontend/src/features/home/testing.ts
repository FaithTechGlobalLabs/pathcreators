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

export function teamSummary(
  overrides: Partial<Schemas['TeamSummaryOut']> & { phase?: 'live' | 'upcoming' | 'past' } = {},
): Schemas['TeamSummaryOut'] {
  const { phase = 'live', ...rest } = overrides
  return {
    id: 'team-1',
    name: 'Lamplight',
    status: 'approved',
    my_role: 'leader',
    event: {
      id: 'ev-1',
      name: 'Beirut Build Night',
      timezone: 'Asia/Beirut',
      max_team_size: 6,
      ...eventTimes(phase),
    },
    ...rest,
  }
}

export function readiness(
  overrides: Partial<Schemas['TeamReadinessOut']> = {},
): Schemas['TeamReadinessOut'] {
  const base: Schemas['TeamReadinessOut'] = {
    team_id: 'team-1',
    role: 'builder',
    is_leader: true,
    environment: 'ready',
    next_step: 'creator',
    done: 3,
    total: 6,
    items: [
      { key: 'intake', status: 'done', reason: 'complete' },
      { key: 'creator', status: 'todo', reason: 'not_signed_in' },
    ],
  }
  return { ...base, ...overrides }
}

export const AI_USAGE = {
  team_id: 'team-1',
  status: 'near_limit',
  percent_used: 85,
  budget_percent_used: 85,
  limiting: 'budget',
  message: 'Your team has used 85% of its AI budget.',
} as unknown as Schemas['TeamAIUsageOut']

export function teamWindow(state: 'open' | 'upcoming' | 'closed' = 'open') {
  const now = Date.now()
  return {
    team_id: 'team-1',
    state,
    opens_at: new Date(now - HOUR).toISOString(),
    closes_at: new Date(now + 3 * HOUR).toISOString(),
    closed_early: false,
    event_name: 'Beirut Build Night',
    timezone: 'Asia/Beirut',
  } as Schemas['TeamWindowOut']
}

export const DEPLOYS = {
  team_id: 'team-1',
  state: 'live',
  app_url: 'https://lamplight.beirut.apps.example.org',
  latest: null,
  live: null,
  recent: [],
} as unknown as Schemas['TeamDeploymentsOut']

export function managedEvent(
  id: string,
  name: string,
  phase: 'live' | 'upcoming' | 'past',
): Schemas['EventOut'] {
  const times = eventTimes(phase)
  return {
    id,
    name,
    timezone: 'Asia/Beirut',
    ...times,
    window_opens_at: times.starts_at,
    window_closes_at: times.ends_at,
    status: phase === 'live' ? 'open' : phase === 'upcoming' ? 'upcoming' : 'ended',
  } as unknown as Schemas['EventOut']
}

type Handler = () => Reply

/** `stubApi` routes for a leader on a live, approved team. */
export function leaderHome(
  team: Schemas['TeamSummaryOut'] = teamSummary(),
  ready: Schemas['TeamReadinessOut'] = readiness(),
): Record<string, Handler> {
  return {
    'GET /api/teams/mine': () => ({ body: [team] }),
    [`GET /api/team-readiness/teams/${team.id}`]: () => ({ body: ready }),
    [`GET /api/ai-usage/teams/${team.id}`]: () => ({ body: AI_USAGE }),
    [`GET /api/event-close/teams/${team.id}/window`]: () => ({ body: teamWindow() }),
    [`GET /api/deployments/teams/${team.id}`]: () => ({ body: DEPLOYS }),
  }
}

/** `stubApi` routes for a manager of a live event (2 to approve, 3 open help) and a past one. */
export function managerHome(): Record<string, Handler> {
  return {
    'GET /api/teams/mine': () => ({ body: [] }),
    'GET /api/events': () => ({
      body: [
        managedEvent('ev-past', 'Nairobi Build Night', 'past'),
        managedEvent('ev-live', 'Beirut Build Night', 'live'),
      ],
    }),
    'GET /api/teams/events/ev-live': () => ({
      body: { event_id: 'ev-live', pending: 2, approved: 4, teams: [] },
    }),
    'GET /api/help/events/ev-live': () => ({
      body: { event_id: 'ev-live', counts: { open: 2, in_progress: 1, resolved: 5 }, requests: [] },
    }),
    'GET /api/alerts/events/ev-live': () => ({
      body: { event_id: 'ev-live', alerts: [{ id: 'a1', active: true }] },
    }),
  }
}
