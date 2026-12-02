import { useQuery } from '@tanstack/react-query'

import type { Schemas } from '../../api/client'
import { ApiError, fieldMessages, type SessionUser } from '../../app/auth/session'
import { ITEMS } from '../readiness/copy'

/**
 * What the signed-in home page shows, shaped like `GET /api/me/home` (X-10, `HomeOut` in
 * backend/src/pathcreators/home/schemas.py on ux/backend-apis).
 *
 * TODO(api): once GET /api/me/home is on main (and the client regenerated), replace
 * `composeHome` with one call: `getJson<HomeData>('/api/me/home')` (or `api.GET`), and swap the
 * local types below for `Schemas['HomeOut']` & co. Until then the same answer is put together
 * here from the endpoints that exist: your teams, the team's checklist, AI usage, AI window and
 * deploys, and for managers the events list with team, help and alert counts per event.
 */

export type HomeRole = 'admin' | 'manager' | 'leader' | 'builder' | 'participant' | 'newcomer'
export type EventPhase = 'upcoming' | 'live' | 'past'
type TeamStatus = Schemas['TeamStatus']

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

export interface HomeStatusStrip {
  deploy: {
    state: Schemas['TeamDeploymentsOut']['state']
    app_url: string | null
    finished_at: string | null
  } | null
  environment: { state: Schemas['TeamReadinessOut']['environment']; ready: boolean } | null
  ai: {
    status: Schemas['TeamAIUsageOut']['status']
    percent_used: number
    limiting_label: string | null
    budget_percent_used: number
    message: string
  } | null
  window: { state: 'upcoming' | 'open' | 'closed'; opens_at: string; closes_at: string } | null
}

export interface HomeTeam {
  id: string
  name: string
  status: TeamStatus
  my_role: 'leader' | 'member'
  is_builder: boolean
  event: { id: string; name: string; timezone: string; starts_at: string; ends_at: string }
  event_phase: EventPhase
  next_action: NextAction
  status_strip: HomeStatusStrip
}

export interface HomeManagedEvent {
  id: string
  name: string
  timezone: string
  starts_at: string
  ends_at: string
  window_closes_at: string
  phase: EventPhase
  status: Schemas['EventStatus']
  counts: {
    teams: { pending: number; approved: number }
    attention: { pending_approvals: number; open_help_requests: number; total: number }
  }
  /** Active alerts. TODO(api): not in `HomeOut`; keep fetching per event or add it there. */
  alerts: number | null
  href: string
}

export interface HomeData {
  role: HomeRole
  team: HomeTeam | null
  other_teams: number
  managed_events: HomeManagedEvent[] | null
}

export const HOME_QUERY_KEY = ['home'] as const

async function getJson<T>(url: string): Promise<T> {
  const response = await fetch(url, {
    credentials: 'same-origin',
    headers: { Accept: 'application/json' },
  })
  if (!response.ok) {
    let code = `http_${String(response.status)}`
    let message = `Request failed with status ${String(response.status)}`
    let fields: Record<string, string> = {}
    try {
      const body = (await response.json()) as {
        detail?: { code?: string; message?: string; fields?: unknown }
      }
      code = body.detail?.code ?? code
      message = body.detail?.message ?? message
      fields = fieldMessages(body.detail?.fields)
    } catch {
      // Not JSON: keep the status.
    }
    throw new ApiError(response.status, code, message, fields)
  }
  return (await response.json()) as T
}

/** A part of the page that failed to load is left out, not the whole page. */
async function optional<T>(load: Promise<T>): Promise<T | null> {
  try {
    return await load
  } catch {
    return null
  }
}

export function phaseOf(starts: string, ends: string, now = Date.now()): EventPhase {
  if (now < Date.parse(starts)) return 'upcoming'
  if (now < Date.parse(ends)) return 'live'
  return 'past'
}

const PHASE_RANK: Record<EventPhase, number> = { live: 0, upcoming: 1, past: 2 }

/** Live first (ending soonest), then upcoming (soonest), then past (latest): as the API sorts. */
export function byCurrent<T>(
  items: readonly T[],
  eventOf: (item: T) => { starts_at: string; ends_at: string },
  now = Date.now(),
): T[] {
  const key = (item: T): [number, number] => {
    const { starts_at, ends_at } = eventOf(item)
    const phase = phaseOf(starts_at, ends_at, now)
    const moment =
      phase === 'live'
        ? Date.parse(ends_at)
        : phase === 'upcoming'
          ? Date.parse(starts_at)
          : -Date.parse(ends_at)
    return [PHASE_RANK[phase], moment]
  }
  return [...items].sort((a, b) => {
    const [pa, ma] = key(a)
    const [pb, mb] = key(b)
    return pa - pb || ma - mb
  })
}

type Readiness = Schemas['TeamReadinessOut']

/** The interim next step, following the API's rules (`domain/teams/mine.py`, `next_action`). */
export function nextActionFor(
  team: { id: string; status: TeamStatus; my_role: 'leader' | 'member' },
  phase: EventPhase,
  readiness: Readiness | null,
): NextAction {
  const page = `/teams/${team.id}`
  if (team.status === 'withdrawn' || phase === 'past') {
    return { kind: 'view_team', label: 'View your team', href: page }
  }
  if (team.status === 'rejected') {
    return team.my_role === 'leader'
      ? {
          kind: 'see_decision',
          label: "See why your team wasn't approved",
          href: `${page}#section-approval`,
        }
      : { kind: 'view_team', label: 'View your team', href: page }
  }
  const item = (key: string) => readiness?.items.find((i) => i.key === key)
  const intake = item('intake')
  if (phase === 'upcoming' && intake && intake.status !== 'done') {
    return intake.reason === 'not_started'
      ? { kind: 'start_intake', label: 'Start your intake', href: `${page}/intake` }
      : { kind: 'continue_intake', label: 'Finish your intake', href: `${page}/intake` }
  }
  if (team.status === 'pending') {
    return {
      kind: 'await_approval',
      label: 'Waiting for approval',
      href: `${page}#section-approval`,
    }
  }
  if (phase === 'live') {
    const creator = item('creator')
    if (readiness?.role === 'builder' && creator && creator.status !== 'done') {
      return {
        kind: 'connect_creator',
        label: 'Connect Creator on your laptop',
        href: `${page}#section-${ITEMS.creator.section}`,
      }
    }
    return { kind: 'open_team', label: 'Open your team page', href: page }
  }
  return { kind: 'get_ready', label: 'Get ready for the event', href: page }
}

const LIMIT_LABELS: Record<string, string> = {
  budget: "your team's AI budget",
  spend_cap: "the event's spend cap",
  tokens: "your team's AI tokens",
  requests: "your team's AI requests",
}

function isManager(user: SessionUser): boolean {
  return (
    user.roles.includes('admin') ||
    user.roles.includes('event-manager') ||
    user.event_roles.some((grant) => grant.role === 'event-manager')
  )
}

/** At most this many live or upcoming events get per-event counts (three reads each). */
const MAX_COUNTED_EVENTS = 6

async function composeTeam(summary: Schemas['TeamSummaryOut']): Promise<HomeTeam> {
  const id = encodeURIComponent(summary.id)
  const phase = phaseOf(summary.event.starts_at, summary.event.ends_at)
  const approved = summary.status === 'approved'
  const [readiness, usage, window, deploys] = await Promise.all([
    optional(getJson<Readiness>(`/api/team-readiness/teams/${id}`)),
    approved
      ? optional(getJson<Schemas['TeamAIUsageOut']>(`/api/ai-usage/teams/${id}`))
      : Promise.resolve(null),
    optional(getJson<Schemas['TeamWindowOut']>(`/api/event-close/teams/${id}/window`)),
    approved
      ? optional(getJson<Schemas['TeamDeploymentsOut']>(`/api/deployments/teams/${id}`))
      : Promise.resolve(null),
  ])
  const latest = deploys?.latest ?? null
  return {
    id: summary.id,
    name: summary.name,
    status: summary.status,
    my_role: summary.my_role,
    is_builder: readiness?.role === 'builder',
    event: {
      id: summary.event.id,
      name: summary.event.name,
      timezone: summary.event.timezone,
      starts_at: summary.event.starts_at,
      ends_at: summary.event.ends_at,
    },
    event_phase: phase,
    next_action: nextActionFor(summary, phase, readiness),
    status_strip: {
      deploy: deploys
        ? {
            state: deploys.state,
            app_url: deploys.app_url,
            finished_at: latest?.finished_at ?? null,
          }
        : null,
      environment: readiness
        ? { state: readiness.environment, ready: readiness.environment === 'ready' }
        : null,
      ai: usage
        ? {
            status: usage.status,
            percent_used: Math.round(usage.percent_used),
            limiting_label: usage.limiting ? (LIMIT_LABELS[usage.limiting] ?? null) : null,
            budget_percent_used: Math.round(usage.budget_percent_used),
            message: usage.message,
          }
        : null,
      window: window
        ? { state: window.state, opens_at: window.opens_at, closes_at: window.closes_at }
        : null,
    },
  }
}

async function composeEvent(
  event: Schemas['EventOut'],
  counted: boolean,
): Promise<HomeManagedEvent> {
  const id = encodeURIComponent(event.id)
  const [teams, inbox, alerts] = counted
    ? await Promise.all([
        optional(getJson<Schemas['EventTeamsOut']>(`/api/teams/events/${id}`)),
        optional(getJson<Schemas['InboxOut']>(`/api/help/events/${id}`)),
        optional(getJson<Schemas['EventAlertsOut']>(`/api/alerts/events/${id}`)),
      ])
    : [null, null, null]
  const pending = teams?.pending ?? 0
  const help = (inbox?.counts.open ?? 0) + (inbox?.counts.in_progress ?? 0)
  return {
    id: event.id,
    name: event.name,
    timezone: event.timezone,
    starts_at: event.starts_at,
    ends_at: event.ends_at,
    window_closes_at: event.window_closes_at,
    phase: phaseOf(event.starts_at, event.ends_at),
    status: event.status,
    counts: {
      teams: { pending, approved: teams?.approved ?? 0 },
      attention: { pending_approvals: pending, open_help_requests: help, total: pending + help },
    },
    alerts: alerts ? alerts.alerts.filter((a) => a.active).length : null,
    href: `/events/${event.id}`,
  }
}

/** The interim home answer (see the TODO(api) at the top). */
export async function composeHome(user: SessionUser): Promise<HomeData> {
  const manager = isManager(user)
  const [mine, events] = await Promise.all([
    optional(getJson<Schemas['TeamSummaryOut'][]>('/api/teams/mine')),
    manager ? optional(getJson<Schemas['EventOut'][]>('/api/events')) : Promise.resolve(null),
  ])
  if (mine === null && (!manager || events === null)) {
    // Nothing loaded at all: let the page say so and offer to try again.
    throw new ApiError(503, 'home_unavailable', "We couldn't load your home page.")
  }
  const teams = byCurrent(
    (mine ?? []).filter((t) => t.status !== 'withdrawn'),
    (t) => t.event,
  )
  const first = teams[0]
  const team = first ? await composeTeam(first) : null

  let managed: HomeManagedEvent[] | null = null
  if (manager) {
    const ordered = byCurrent(events ?? [], (e) => e).slice(0, 20)
    managed = await Promise.all(
      ordered.map((event, i) =>
        composeEvent(event, i < MAX_COUNTED_EVENTS && event.status !== 'ended'),
      ),
    )
  }

  let role: HomeRole
  if (user.roles.includes('admin')) role = 'admin'
  else if (manager) role = 'manager'
  else if (team?.my_role === 'leader') role = 'leader'
  else if (team?.is_builder) role = 'builder'
  else if (team) role = 'participant'
  else role = 'newcomer'

  return { role, team, other_teams: Math.max(teams.length - 1, 0), managed_events: managed }
}

/**
 * The home dashboard's data, for the signed-in person. The shell reads it too (the role under
 * your name, the console's "needs you" count), from the same cache entry; only the home page
 * keeps it fresh while open (`poll`).
 */
export function useHome(user: SessionUser | null, { poll = false }: { poll?: boolean } = {}) {
  return useQuery({
    queryKey: [...HOME_QUERY_KEY, user?.id ?? 'nobody'],
    queryFn: () => composeHome(user as SessionUser),
    enabled: user !== null,
    staleTime: 15_000,
    refetchInterval: poll ? 60_000 : false,
  })
}

/** What needs a manager across their live and upcoming events: approvals plus open help. */
export function attentionTotal(data: HomeData | undefined): number {
  return (data?.managed_events ?? [])
    .filter((event) => event.phase !== 'past')
    .reduce((sum, event) => sum + event.counts.attention.total, 0)
}
