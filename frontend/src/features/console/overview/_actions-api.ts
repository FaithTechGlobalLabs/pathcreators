import { useQuery, type QueryClient, type QueryKey } from '@tanstack/react-query'

import type { Schemas } from '../../../api/client'
import { ApiError, sendJson } from '../../../app/auth/session'
import {
  allowanceCents,
  centsInput,
  costCents,
  formatAllowance,
  formatCost,
  typedCents,
} from '../../../lib/money'
import { EVENTS_QUERY_KEY, eventAccessQueryKey, eventTeamsQueryKey } from '../../events/api'
import { repositoryQueryKey } from '../../team-repo/api'
import { environmentsQueryKey } from '../panels/_team-environments-api'
import { getJson } from './_intake-summary-api'
import { teamOverviewQueryKey, type EventOverview, type TeamOverview } from './_team-overview-api'

/**
 * The console's per-team actions (E12.S2, OPS-02). Each action calls the API of the story that
 * owns it (approve: E05.S4, provision: E07.S1, suspend and close early: E06.S4, resend invites:
 * E07.S2); the quota and "create the repository on the team's behalf" use the console's own
 * routes (`/api/console-actions`). The API checks who may act and audits every change.
 */
export type TeamQuota = Schemas['TeamQuotaOut']
export type TeamQuotaInput = Schemas['TeamQuotaIn']
export type TeamQuotaChange = Schemas['TeamQuotaChangeOut']

const quiet = { updateSession: false } as const

export function teamQuotaQueryKey(teamId: string) {
  return ['console-actions', 'quota', teamId] as const
}

function consoleUrl(teamId: string, rest: string): string {
  return `/api/console-actions/teams/${encodeURIComponent(teamId)}${rest}`
}

export function useTeamQuota(teamId: string, enabled = true) {
  return useQuery({
    queryKey: teamQuotaQueryKey(teamId),
    queryFn: () => getJson<TeamQuota>(consoleUrl(teamId, '/quota')),
    enabled: enabled && teamId !== '',
  })
}

export function setTeamQuota(client: QueryClient, teamId: string, body: TeamQuotaInput) {
  return sendJson<TeamQuotaChange>(client, 'PUT', consoleUrl(teamId, '/quota'), body, quiet)
}

export function createRepositoryForTeam(client: QueryClient, teamId: string, name: string) {
  return sendJson<Schemas['TeamRepositoryOut']>(
    client,
    'POST',
    consoleUrl(teamId, '/repository'),
    { name },
    quiet,
  )
}

/** What to refetch after acting on a team of `eventId`: everything the console shows of it. */
export function refreshKeys(eventId: string, teamId?: string): QueryKey[] {
  const keys: QueryKey[] = [
    teamOverviewQueryKey(eventId),
    eventAccessQueryKey(eventId),
    eventTeamsQueryKey(eventId),
    environmentsQueryKey(eventId),
    ['console-audit'],
  ]
  if (teamId) keys.push(repositoryQueryKey(teamId), teamQuotaQueryKey(teamId))
  else keys.push(EVENTS_QUERY_KEY)
  return keys
}

/**
 * Change one team's row in the cached overview straight away (the optimistic status), and
 * return how to put it back if the API refuses.
 */
export function patchTeam(
  client: QueryClient,
  eventId: string,
  teamId: string,
  patch: (team: TeamOverview) => TeamOverview,
): () => void {
  const key = teamOverviewQueryKey(eventId)
  const before = client.getQueryData<EventOverview>(key)
  if (!before) return () => undefined
  client.setQueryData<EventOverview>(key, {
    ...before,
    teams: before.teams.map((t) => (t.team_id === teamId ? patch(t) : t)),
  })
  return () => {
    client.setQueryData(key, before)
  }
}

export function without<T>(items: readonly T[], ...drop: T[]): T[] {
  return items.filter((item) => !drop.includes(item))
}

/** Codes whose API message already says what happened and what to do (voice guide §4). */
const MESSAGES: Record<string, string> = {
  forbidden: "Your account can't do this for this event. Ask a FaithTech admin if it should.",
  not_found: "We can't find that team any more. It may have been removed.",
  not_signed_in: 'Your session has ended. Sign in again, then try once more.',
  csrf_failed: 'This page is out of date. Reload it, then try again.',
}

/** Plain words for whatever went wrong. */
export function actionErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (MESSAGES[error.code]) return MESSAGES[error.code] ?? ''
    if (error.status === 403) return MESSAGES.forbidden ?? ''
    if (!error.code.startsWith('http_')) return error.message
    return "This didn't work, and it's on our side. Try again in a minute."
  }
  return "We couldn't reach PathCreators. Check your internet connection, then try again."
}

export function fieldErrors(error: unknown): Readonly<Record<string, string>> {
  return error instanceof ApiError ? error.fields : {}
}

// --- the AI quota form -----------------------------------------------------------------------

export type QuotaField =
  'budget_usd' | 'token_limit' | 'request_limit' | 'rate_per_minute' | 'burst' | 'max_concurrent'

export const QUOTA_FIELDS: { field: QuotaField; label: string; help: string; min: number }[] = [
  {
    field: 'budget_usd',
    label: 'AI budget (US dollars)',
    help: 'What the team may spend on AI.',
    min: 0,
  },
  {
    field: 'token_limit',
    label: 'Token limit',
    help: 'Tokens the team may use in all. 0 means no AI.',
    min: 0,
  },
  {
    field: 'request_limit',
    label: 'Request limit',
    help: 'Requests the team may send in all.',
    min: 0,
  },
  { field: 'rate_per_minute', label: 'Requests per minute', help: 'For the whole team.', min: 1 },
  { field: 'burst', label: 'Burst', help: 'Requests allowed at once above the rate.', min: 1 },
  {
    field: 'max_concurrent',
    label: 'Requests at once',
    help: 'In flight at the same time.',
    min: 1,
  },
]

export type QuotaForm = Record<QuotaField, string>

export function formOf(quota: TeamQuota): QuotaForm {
  return {
    // In cents, rounded down like everywhere else: never 40.99432 (#35).
    budget_usd: centsInput(allowanceCents(quota.budget_usd)),
    token_limit: String(quota.token_limit),
    request_limit: String(quota.request_limit),
    rate_per_minute: String(quota.rate_per_minute),
    burst: String(quota.burst),
    max_concurrent: String(quota.max_concurrent),
  }
}

/** The fields whose value changed, as the API takes them; problems by field. */
/** E13.S3: the spend cap minus the team's fixed costs; the API refuses more. */
export function maxBudgetWords(quota: TeamQuota): string {
  return `The most AI budget ${quota.team_name} can have is ${formatAllowance(quota.max_budget_usd)}: the event's spend cap minus its hosting, database and build costs.`
}

/** Limits in the form at or below what the team has already used: saving pauses its AI. */
export function belowUsage(quota: TeamQuota, form: QuotaForm): string[] {
  const found: string[] = []
  const budget = typedCents(form.budget_usd)
  const tokens = Number(form.token_limit)
  const requests = Number(form.request_limit)
  if (quota.used_usd > 0 && Number.isFinite(budget) && budget <= costCents(quota.used_usd)) {
    found.push(
      `The budget is at or below what the team has already spent (${formatCost(quota.used_usd)}).`,
    )
  }
  if (quota.used_tokens > 0 && Number.isFinite(tokens) && tokens <= quota.used_tokens) {
    found.push(
      `The token limit is at or below what the team has already used (${quota.used_tokens.toLocaleString('en-US')}).`,
    )
  }
  if (quota.used_requests > 0 && Number.isFinite(requests) && requests <= quota.used_requests) {
    found.push(
      `The request limit is at or below what the team has already sent (${quota.used_requests.toLocaleString('en-US')}).`,
    )
  }
  return found
}

export function quotaChanges(
  quota: TeamQuota,
  form: QuotaForm,
): { body: TeamQuotaInput; problems: Record<string, string> } {
  const body: TeamQuotaInput = {}
  const problems: Record<string, string> = {}
  const before = formOf(quota)
  for (const { field, label, min } of QUOTA_FIELDS) {
    const raw = form[field].trim()
    if (raw === before[field]) continue
    const value = Number(raw)
    const whole = field !== 'budget_usd'
    if (raw === '' || !Number.isFinite(value) || (whole && !Number.isInteger(value))) {
      problems[field] = whole ? `${label}: give a whole number.` : `${label}: give an amount.`
    } else if (value < min) {
      problems[field] =
        min > 0 ? `${label} must be at least ${String(min)}.` : `${label} can't be negative.`
    } else if (field === 'budget_usd' && typedCents(raw) > allowanceCents(quota.max_budget_usd)) {
      problems[field] = maxBudgetWords(quota)
    } else if (field === 'budget_usd') {
      body.budget_usd = centsInput(typedCents(raw)) // text in whole cents, so it stays exact
    } else {
      body[field] = value
    }
  }
  return { body, problems }
}
