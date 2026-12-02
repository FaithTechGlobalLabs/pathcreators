import { useQuery } from '@tanstack/react-query'

import { api, type Schemas } from '../../../api/client'
import { ApiError } from '../../../app/auth/session'
import { DEPLOY_STATUS } from '../../../lib/status-labels'

/**
 * The live status the team page shows in more than one place (the Overview's status strip and
 * the Build tab's sections): the app's deploys, the team's AI usage and when AI access opens and
 * closes. One query each, shared by key, so the Overview costs no extra request.
 */

/** The team's web address and its deploys, as the API tells its members (E07.S4, GIT-07). */
export type TeamDeployments = Schemas['TeamDeploymentsOut']
export type Deployment = Schemas['DeploymentOut']
/** The team's AI usage as the API tells its members (E06.S3, GW-09, D-06). */
export type TeamAIUsage = Schemas['TeamAIUsageOut']
/** When the team's AI access opens and closes, as the API tells its members (E13.S1). */
export type TeamWindow = Schemas['TeamWindowOut']

/** How often the deploys are looked at again while one runs, and otherwise. */
const DEPLOYING_POLL_MS = 5_000
const IDLE_POLL_MS = 30_000
/** The gateway writes usage every few seconds; looking again each minute is plenty. */
export const AI_BUDGET_POLL_MS = 60_000
/** Close early and extend show within a minute; the close reminders point here. */
export const WINDOW_POLL_MS = 60_000

const noRetryOn4xx = (count: number, error: unknown) =>
  !(error instanceof ApiError && error.status < 500) && count < 1

/** Only ever link to an https address (the team's app, the GitHub run). */
export function safeUrl(value: string | null | undefined): string | null {
  if (!value) return null
  try {
    const url = new URL(value)
    return url.protocol === 'https:' ? url.href : null
  } catch {
    return null
  }
}

async function getDeployments(teamId: string): Promise<TeamDeployments> {
  const response = await fetch(`/api/deployments/teams/${encodeURIComponent(teamId)}`, {
    credentials: 'same-origin',
    headers: { Accept: 'application/json' },
  })
  if (!response.ok) {
    let code = `http_${String(response.status)}`
    let message = `Request failed with status ${String(response.status)}`
    try {
      const body = (await response.json()) as { detail?: { code?: string; message?: string } }
      code = body.detail?.code ?? code
      message = body.detail?.message ?? message
    } catch {
      // Not JSON: keep the status.
    }
    throw new ApiError(response.status, code, message, {})
  }
  return (await response.json()) as TeamDeployments
}

export function deploymentsQueryKey(teamId: string) {
  return ['deployments', teamId] as const
}

/** The app's address and deploys; looks again every 5 seconds while a deploy runs. */
export function useTeamDeployments(teamId: string, enabled: boolean) {
  return useQuery({
    queryKey: deploymentsQueryKey(teamId),
    queryFn: () => getDeployments(teamId),
    enabled: enabled && teamId !== '',
    refetchInterval: (query) =>
      query.state.data?.state === 'deploying' ? DEPLOYING_POLL_MS : IDLE_POLL_MS,
    retry: noRetryOn4xx,
  })
}

/** Turn an openapi-fetch failure into the `ApiError` the rest of the page expects. */
function toApiError(error: unknown, response: Response): ApiError {
  const detail = (error as { detail?: { code?: string; message?: string } } | undefined)?.detail
  return new ApiError(
    response.status,
    detail?.code ?? `http_${String(response.status)}`,
    detail?.message ?? `Request failed with status ${String(response.status)}`,
    {},
  )
}

export function aiBudgetQueryKey(teamId: string) {
  return ['ai-usage', teamId] as const
}

async function getUsage(teamId: string): Promise<TeamAIUsage> {
  const { data, error, response } = await api.GET('/api/ai-usage/teams/{team_id}', {
    params: { path: { team_id: teamId } },
    // An absolute same-origin URL, and the current `fetch` (so tests' stubs are used too).
    baseUrl: window.location.origin,
    fetch: (request: Request) => fetch(request),
  })
  if (data) return data
  throw toApiError(error, response)
}

export function useAIUsage(teamId: string, enabled: boolean) {
  return useQuery({
    queryKey: aiBudgetQueryKey(teamId),
    queryFn: () => getUsage(teamId),
    enabled: enabled && teamId !== '',
    refetchInterval: AI_BUDGET_POLL_MS,
    retry: noRetryOn4xx,
  })
}

export function windowQueryKey(teamId: string) {
  return ['event-close', 'window', teamId] as const
}

async function getWindow(teamId: string): Promise<TeamWindow> {
  const { data, error, response } = await api.GET('/api/event-close/teams/{team_id}/window', {
    params: { path: { team_id: teamId } },
    baseUrl: window.location.origin,
    fetch: (request: Request) => fetch(request),
  })
  if (data) return data
  throw toApiError(error, response)
}

export function useTeamWindow(teamId: string, enabled: boolean) {
  return useQuery({
    queryKey: windowQueryKey(teamId),
    queryFn: () => getWindow(teamId),
    enabled: enabled && teamId !== '',
    refetchInterval: WINDOW_POLL_MS,
    retry: noRetryOn4xx,
  })
}

/** The app's state in one word or two, the same everywhere on the page (audit T-05). */
export const APP_STATE: Record<
  TeamDeployments['state'],
  { label: string; status: 'idle' | 'pending' | 'running' | 'success' | 'failed' }
> = {
  no_address: { label: 'Setting up', status: 'pending' },
  never_deployed: { label: DEPLOY_STATUS.never_deployed, status: 'idle' },
  deploying: { label: DEPLOY_STATUS.deploying, status: 'running' },
  live: { label: DEPLOY_STATUS.live, status: 'success' },
  failed: { label: DEPLOY_STATUS.failed, status: 'failed' },
}

/** One deploy's state, in the same words (a succeeded deploy that is no longer live is
 * "Deployed"; the one serving the app is "Live"). */
export function deployLabel(
  deployment: Deployment,
  liveId: string | null | undefined,
): { label: string; status: 'running' | 'success' | 'failed' | 'idle' } {
  switch (deployment.status) {
    case 'in_progress':
      return { label: DEPLOY_STATUS.deploying, status: 'running' }
    case 'succeeded':
      return deployment.id === liveId
        ? { label: DEPLOY_STATUS.live, status: 'success' }
        : { label: 'Deployed', status: 'idle' }
    case 'failed':
      return { label: DEPLOY_STATUS.failed, status: 'failed' }
    case 'stalled':
      return { label: 'Stopped', status: 'failed' }
  }
}

/** The limit `percent_used` is about, in words (T-03: say which one binds). */
export const LIMIT_NAMES: Record<NonNullable<TeamAIUsage['limiting']>, string> = {
  budget: 'Spend',
  spend_cap: 'Spend',
  tokens: 'Tokens',
  requests: 'Requests',
}
