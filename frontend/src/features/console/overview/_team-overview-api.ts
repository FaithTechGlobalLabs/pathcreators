import { useQuery } from '@tanstack/react-query'

import type { Schemas } from '../../../api/client'
import { ApiError } from '../../../app/auth/session'
import type { Status } from '../../../components/ui/status-dot'
import { getJson } from './_intake-summary-api'
import { DEPLOY_STATUS } from '../../../lib/status-labels'

/** Every team of one event, with its readiness and usage (E12.S1, OPS-01). */
export type EventOverview = Schemas['EventOverviewOut']
export type TeamOverview = Schemas['TeamOverviewOut']
export type Stage = Schemas['OverviewStage']
export type Attention = Schemas['Attention']

export function teamOverviewQueryKey(eventId: string) {
  return ['console-overview', 'event', eventId] as const
}

/** Refreshes every 30 seconds while open: during the event things move quickly. */
export function useTeamOverview(eventId: string, enabled = true) {
  return useQuery({
    queryKey: teamOverviewQueryKey(eventId),
    queryFn: () => getJson<EventOverview>(`/api/console-overview/events/${eventId}`),
    refetchInterval: 30_000,
    enabled,
  })
}

export function overviewErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 403) {
      return "Only this event's managers can see its teams. Ask a FaithTech admin if you think you should be one."
    }
    if (error.code === 'not_signed_in') return 'Your session has ended. Sign in again.'
    if (!error.code.startsWith('http_')) return error.message
  }
  return 'Something went wrong on our side. Try again in a minute.'
}

// --- words for the keys the API sends --------------------------------------------------------

export const STAGES: Stage[] = [
  'awaiting_approval',
  'setting_up',
  'failed',
  'awaiting_repo',
  'ready',
  'active',
  'closed',
  'removing',
  'rejected',
]

export const STAGE_LABELS: Record<Stage, string> = {
  awaiting_approval: 'Waiting for approval',
  rejected: 'Not approved',
  setting_up: 'Setting up',
  failed: 'Setup failed',
  awaiting_repo: 'Waiting for the repository',
  ready: 'Ready',
  active: 'Active',
  closed: 'Closed',
  removing: 'Being removed',
}

/**
 * Reasons most urgent first: the backend's `Attention` order (console_overview/attention.py).
 * The default sort and the API's own order both rank teams by it.
 */
export const ATTENTION_ORDER: readonly Attention[] = [
  'provisioning_failed',
  'repo_problem',
  'budget_high',
  'database_near_limit',
  'help_open',
  'awaiting_approval',
  'usernames_missing',
  'invites_failed',
  'invites_pending',
  'no_repo',
  'builders_not_onboarded',
  'no_deploy',
  'deploy_failed',
]

/**
 * How urgent a team is, higher first: its most urgent reason's place in `ATTENTION_ORDER`, then
 * more reasons before fewer; 0 for a team on track. Same order as the API sends.
 */
export function urgencyScore(attention: readonly Attention[]): number {
  if (attention.length === 0) return 0
  const top = Math.min(...attention.map((a) => ATTENTION_ORDER.indexOf(a)))
  return (ATTENTION_ORDER.length - top) * 100 + attention.length
}

export const ATTENTION_LABELS: Record<Attention, string> = {
  provisioning_failed: 'Setup failed',
  repo_problem: 'Repository problem',
  budget_high: 'AI budget 80%+',
  database_near_limit: 'Database nearly full',
  help_open: 'Asked for help',
  awaiting_approval: 'Waiting for approval',
  usernames_missing: 'GitHub username missing',
  invites_failed: 'Invite failed',
  invites_pending: 'Invite waiting over 24 h',
  no_repo: 'No repository',
  builders_not_onboarded: 'Builder not signed in',
  no_deploy: DEPLOY_STATUS.never_deployed,
  deploy_failed: 'Last deploy failed',
}

export const ATTENTION_VARIANTS: Record<Attention, 'destructive' | 'warning' | 'info' | 'outline'> =
  {
    provisioning_failed: 'destructive',
    repo_problem: 'destructive',
    budget_high: 'warning',
    database_near_limit: 'warning',
    help_open: 'warning',
    awaiting_approval: 'outline',
    usernames_missing: 'info',
    invites_failed: 'destructive',
    invites_pending: 'info',
    no_repo: 'info',
    builders_not_onboarded: 'info',
    no_deploy: 'info',
    deploy_failed: 'destructive',
  }

export const LIMITING_LABELS: Record<string, string> = {
  budget: 'of budget',
  spend_cap: 'of spend cap',
  tokens: 'of tokens',
  requests: 'of requests',
}

export function usd(amount: number, digits = 2): string {
  return `$${amount.toFixed(digits)}`
}

export function megabytes(bytes: number | null): string {
  if (bytes === null) return 'Not measured yet'
  const mb = bytes / (1024 * 1024)
  return mb >= 1024 ? `${(mb / 1024).toFixed(1)} GB` : `${String(Math.round(mb))} MB`
}

export function limitText(mb: number): string {
  return mb >= 1024 && mb % 1024 === 0 ? `${String(mb / 1024)} GB` : `${String(mb)} MB`
}

/** "20 min ago", relative to when the overview was made (so a cached answer reads honestly). */
export function ago(iso: string, now: string): string {
  const minutes = Math.round((Date.parse(now) - Date.parse(iso)) / 60_000)
  if (minutes < 1) return 'just now'
  if (minutes < 60) return `${String(minutes)} min ago`
  const hours = Math.round(minutes / 60)
  if (hours < 48) return `${String(hours)} h ago`
  return `${String(Math.round(hours / 24))} days ago`
}

// --- filtering and sorting -------------------------------------------------------------------

export interface Filters {
  attentionOnly: boolean
  stage: Stage | 'all'
  search: string
}

export const NO_FILTERS: Filters = { attentionOnly: false, stage: 'all', search: '' }

export function applyFilters(teams: TeamOverview[], filters: Filters): TeamOverview[] {
  const needle = filters.search.trim().toLocaleLowerCase()
  return teams.filter(
    (t) =>
      (!filters.attentionOnly || t.needs_attention) &&
      (filters.stage === 'all' || t.stage === filters.stage) &&
      (needle === '' || t.team_name.toLocaleLowerCase().includes(needle)),
  )
}

export type SortKey =
  | 'team'
  | 'attention'
  | 'members'
  | 'intake'
  | 'usernames'
  | 'setup'
  | 'repo'
  | 'invites'
  | 'onboarded'
  | 'ai'
  | 'design'
  | 'deploy'
  | 'spend'
  | 'help'
  | 'database'

export interface Sort {
  key: SortKey
  direction: 'ascending' | 'descending'
}

/** Most urgent first, exactly as the API sends them (`urgencyScore`). */
export const DEFAULT_SORT: Sort = { key: 'attention', direction: 'descending' }

const ratio = (part: number, whole: number) => (whole > 0 ? part / whole : 1)

const SORT_VALUE: Record<SortKey, (t: TeamOverview) => number | string> = {
  team: (t) => t.team_name.toLocaleLowerCase(),
  attention: (t) => urgencyScore(t.attention),
  members: (t) => t.members.total,
  intake: (t) => ratio(t.intake.complete, t.intake.total),
  usernames: (t) => t.usernames.missing + t.usernames.unverified,
  setup: (t) => STAGES.indexOf(t.stage),
  repo: (t) => (t.repo.created ? 2 : t.repo.requested ? 1 : 0),
  invites: (t) => t.invites.failed * 1000 + t.invites.pending_over_24h * 10 + t.invites.pending,
  onboarded: (t) => ratio(t.onboarding.onboarded, t.onboarding.builders),
  ai: (t) => t.ai.percent_used,
  // Teams with no design count yet sort below every measured one.
  design: (t) => (t.design && t.design.status !== 'not_set_up' ? t.design.percent_used : -1),
  deploy: (t) => (t.last_deploy ? Date.parse(t.last_deploy.started_at) : 0),
  spend: (t) => t.ai.used_usd,
  help: (t) => t.help.open + t.help.in_progress,
  database: (t) => (t.database?.bytes ?? 0) / ((t.database?.limit_mb ?? 1) * 1024 * 1024),
}

export function applySort(teams: TeamOverview[], sort: Sort): TeamOverview[] {
  const value = SORT_VALUE[sort.key]
  const sign = sort.direction === 'ascending' ? 1 : -1
  return [...teams].sort((a, b) => {
    const x = value(a)
    const y = value(b)
    const order = x < y ? -1 : x > y ? 1 : 0
    // Ties keep a stable, readable order: by name.
    return order * sign || a.team_name.localeCompare(b.team_name)
  })
}

// --- the teams table (C-02, C-04) -------------------------------------------------------------

/** How each stage reads as a status pill. */
export const STAGE_STATUS: Record<Stage, Status> = {
  awaiting_approval: 'pending',
  rejected: 'idle',
  setting_up: 'running',
  failed: 'failed',
  awaiting_repo: 'warning',
  ready: 'success',
  active: 'success',
  closed: 'idle',
  removing: 'running',
}

export type TeamView = 'all' | 'attention' | 'awaiting'

export interface TeamFilters {
  view: TeamView
  stage: Stage | 'all'
  search: string
}

export const NO_TEAM_FILTERS: TeamFilters = { view: 'all', stage: 'all', search: '' }

export function filterTeams(teams: TeamOverview[], filters: TeamFilters): TeamOverview[] {
  return applyFilters(teams, {
    attentionOnly: filters.view === 'attention',
    stage: filters.view === 'awaiting' ? 'awaiting_approval' : filters.stage,
    search: filters.search,
  })
}

/** "Lamplight 01", "Beacon 02" … with the most urgent first, as the API sends them. */
export function byUrgency(teams: TeamOverview[]): TeamOverview[] {
  return applySort(teams, DEFAULT_SORT)
}

/** AI spend so far against what the teams may spend (their spend caps), for the KPI. */
export function aiSpend(teams: TeamOverview[]): { used: number; cap: number } {
  const metered = teams.filter((t) => t.ai.status !== 'not_set_up')
  return {
    used: metered.reduce((sum, t) => sum + t.ai.used_usd, 0),
    cap: metered.reduce((sum, t) => sum + t.ai.spend_cap_usd, 0),
  }
}
