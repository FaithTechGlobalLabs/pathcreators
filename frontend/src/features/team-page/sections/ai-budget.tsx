import { useQuery } from '@tanstack/react-query'

import { api, type Schemas } from '../../../api/client'
import { ApiError } from '../../../app/auth/session'
import { Alert, AlertDescription, AlertTitle } from '../../../components/ui/alert'
import { Button } from '../../../components/ui/button'
import { Progress } from '../../../components/ui/progress'
import { errorMessage, useTeam } from '../../teams/api'
import type { TeamPageSection, TeamPageSectionProps } from '../registry'

/** The team's AI usage as the API tells its members (E06.S3, GW-09, D-06). */
export type TeamAIUsage = Schemas['TeamAIUsageOut']

/** The gateway writes usage every few seconds; looking again each minute is plenty. */
export const AI_BUDGET_POLL_MS = 60_000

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
  const detail = (error as { detail?: { code?: string; message?: string } } | undefined)?.detail
  throw new ApiError(
    response.status,
    detail?.code ?? `http_${String(response.status)}`,
    detail?.message ?? `Request failed with status ${String(response.status)}`,
    {},
  )
}

export function useAIUsage(teamId: string, enabled: boolean) {
  return useQuery({
    queryKey: aiBudgetQueryKey(teamId),
    queryFn: () => getUsage(teamId),
    enabled: enabled && teamId !== '',
    refetchInterval: AI_BUDGET_POLL_MS,
    retry: (count, error) => !(error instanceof ApiError && error.status < 500) && count < 1,
  })
}

const dollars = new Intl.NumberFormat('en-US', {
  style: 'currency',
  currency: 'USD',
  minimumFractionDigits: 2,
})
const count = new Intl.NumberFormat('en-US')

/**
 * "AI budget": how much of the team's shared AI budget is used (D-06: shown as a share of a
 * budget, not in tokens). One bar for the whole team, the plain message from the API, and a
 * warning from 80 %. Shown to approved teams.
 */
function AIBudget({ teamId }: TeamPageSectionProps) {
  const team = useTeam(teamId).data
  const usage = useAIUsage(teamId, team !== undefined)
  if (!team) return null

  if (usage.isPending) {
    return (
      <p role="status" className="text-muted-foreground">
        Loading your team's AI budget…
      </p>
    )
  }
  if (usage.isError) {
    if (usage.error instanceof ApiError && usage.error.status === 404) {
      return <p className="text-muted-foreground">Only the team's members can see its budget.</p>
    }
    return (
      <Alert variant="destructive" role="alert">
        <AlertTitle>We couldn't load your team's AI budget.</AlertTitle>
        <AlertDescription>
          <p>{errorMessage(usage.error)}</p>
          <div>
            <Button variant="outline" size="sm" onClick={() => void usage.refetch()}>
              Try again
            </Button>
          </div>
        </AlertDescription>
      </Alert>
    )
  }

  const data = usage.data
  if (data.status === 'not_set_up') {
    return <p className="text-muted-foreground">{data.message}</p>
  }
  const labelId = `ai-budget-label-${teamId}`
  return (
    <div className="space-y-3">
      <p id={labelId} className="text-lg font-semibold">
        {data.percent_used}% of your AI budget used
      </p>
      <Progress value={data.percent_used} aria-labelledby={labelId} />
      <p className="text-sm text-muted-foreground">
        {dollars.format(data.used_usd)} of {dollars.format(data.budget_usd)} ·{' '}
        {count.format(data.requests_used)} of {count.format(data.requests_limit)} requests ·{' '}
        {count.format(data.tokens_used)} of {count.format(data.tokens_limit)} tokens
      </p>
      {data.status === 'ok' && <p>{data.message}</p>}
      {data.status === 'near_limit' && (
        <Alert variant="warning" role="status">
          <AlertTitle>Your team is close to its AI budget.</AlertTitle>
          <AlertDescription>
            <p>{data.message}</p>
          </AlertDescription>
        </Alert>
      )}
      {data.status === 'reached' && (
        <Alert variant="destructive" role="status">
          <AlertTitle>AI is paused for your team.</AlertTitle>
          <AlertDescription>
            <p>{data.message}</p>
            <p>Your code is safe in your team repo.</p>
          </AlertDescription>
        </Alert>
      )}
      <p className="text-sm text-muted-foreground">
        The budget is shared by everyone on the team. It updates every minute.
      </p>
    </div>
  )
}

export const section: TeamPageSection = {
  id: 'ai-budget',
  title: 'AI budget',
  linkLabel: 'Go to your AI budget',
  order: 50,
  group: 'build',
  Component: AIBudget,
  visible: (team) => team.status === 'approved',
}
