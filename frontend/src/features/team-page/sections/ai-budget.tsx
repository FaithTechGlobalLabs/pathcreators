import { RotateCwIcon } from 'lucide-react'

import { ApiError } from '../../../app/auth/session'
import { Alert } from '../../../components/ui/alert'
import { Badge } from '../../../components/ui/badge'
import { Button } from '../../../components/ui/button'
import { Meter } from '../../../components/ui/meter'
import { errorMessage, useTeam } from '../../teams/api'
import type { TeamPageSection, TeamPageSectionProps } from '../registry'
import { SectionSkeleton } from './_skeleton'
import { LIMIT_NAMES, useAIUsage, type TeamAIUsage } from './_status-api'
import { AI_BUDGET_METER_TEXT } from '../../../lib/status-labels'

export { AI_BUDGET_POLL_MS, aiBudgetQueryKey, useAIUsage, type TeamAIUsage } from './_status-api'

const dollars = new Intl.NumberFormat('en-US', {
  style: 'currency',
  currency: 'USD',
  minimumFractionDigits: 2,
})
const count = new Intl.NumberFormat('en-US')
const percent = (used: number, limit: number) => (limit > 0 ? Math.round((used / limit) * 100) : 0)

type LimitKey = 'spend' | 'tokens' | 'requests'

function bindingLimit(usage: TeamAIUsage): LimitKey | null {
  switch (usage.limiting) {
    case 'budget':
    case 'spend_cap':
      return 'spend'
    case 'tokens':
      return 'tokens'
    case 'requests':
      return 'requests'
    default:
      return null
  }
}

/**
 * "AI budget" (E06.S3, D-06, audit T-03): the team's three limits as meters (spend, tokens and
 * requests), with the one the team will hit first named, so "95 %" and "$8.84 of $50.94" never
 * read as a contradiction. The plain message from the API, and a warning from 80 %.
 */
function AIBudget({ teamId }: TeamPageSectionProps) {
  const team = useTeam(teamId).data
  const usage = useAIUsage(teamId, team !== undefined)
  if (!team) return null

  if (usage.isPending) return <SectionSkeleton label="Loading your team's AI budget…" lines={3} />
  if (usage.isError) {
    if (usage.error instanceof ApiError && usage.error.status === 404) {
      return <p className="text-muted-foreground">Only the team's members can see its budget.</p>
    }
    return (
      <Alert
        variant="destructive"
        role="alert"
        icon
        title="We couldn't load your team's AI budget."
        action={
          <Button variant="outline" size="sm" onClick={() => void usage.refetch()}>
            <RotateCwIcon aria-hidden="true" />
            Try again
          </Button>
        }
      >
        <p>{errorMessage(usage.error)}</p>
      </Alert>
    )
  }

  const data = usage.data
  if (data.status === 'not_set_up') {
    return <p className="text-muted-foreground">{data.message}</p>
  }
  const binding = bindingLimit(data)
  const limits: { key: LimitKey; label: string; used: number; valueText: string }[] = [
    {
      key: 'spend',
      label: 'Spend',
      used: data.budget_percent_used,
      valueText: `${dollars.format(data.used_usd)} of ${dollars.format(data.budget_usd)}`,
    },
    {
      key: 'tokens',
      label: 'Tokens',
      used: percent(data.tokens_used, data.tokens_limit),
      valueText: `${count.format(data.tokens_used)} of ${count.format(data.tokens_limit)}`,
    },
    {
      key: 'requests',
      label: 'Requests',
      used: percent(data.requests_used, data.requests_limit),
      valueText: `${count.format(data.requests_used)} of ${count.format(data.requests_limit)}`,
    },
  ]
  return (
    <div className="grid gap-5">
      <div className="grid gap-4 rounded-lg border bg-card p-5">
        <div className="grid gap-1">
          <p className="type-h2 text-foreground tabular-nums">
            {data.percent_used}% of your AI budget used
          </p>
          {binding && (
            <p className="text-sm text-muted-foreground">
              That's your {LIMIT_NAMES[data.limiting ?? 'budget'].toLowerCase()}, the limit your
              team will reach first.
            </p>
          )}
        </div>
        <ul className="grid gap-4" aria-label="Your team's AI limits">
          {limits.map((limit) => (
            <li key={limit.key} data-binding={limit.key === binding || undefined}>
              <Meter
                label={
                  <span className="inline-flex items-center gap-2">
                    {limit.label}
                    {limit.key === binding && <Badge variant="neutral">Closest limit</Badge>}
                  </span>
                }
                value={limit.used}
                max={100}
                valueText={`${limit.valueText} (${String(limit.used)}%)`}
                thresholds={{ warn: 80, danger: 100 }}
                stateText={AI_BUDGET_METER_TEXT}
              />
            </li>
          ))}
        </ul>
      </div>
      {data.status === 'ok' && <p>{data.message}</p>}
      {data.status === 'near_limit' && (
        <Alert variant="warning" icon title="Your team is close to its AI budget.">
          <p className="col-start-2 text-muted-foreground">{data.message}</p>
        </Alert>
      )}
      {data.status === 'reached' && (
        <Alert variant="destructive" icon title="AI is paused for your team.">
          <div className="col-start-2 grid gap-1 text-muted-foreground">
            <p>{data.message}</p>
            <p>Your code is safe in your team repo.</p>
          </div>
        </Alert>
      )}
      <p className="text-sm text-muted-foreground">
        The budget is shared by everyone on the team. It updates every minute. Up to{' '}
        {count.format(data.rate_per_minute)} requests a minute and {data.max_concurrent} at once.
      </p>
    </div>
  )
}

export const section: TeamPageSection = {
  id: 'ai-budget',
  title: 'AI budget',
  linkLabel: 'Go to your AI budget',
  order: 50,
  tab: 'build',
  column: 'side',
  Component: AIBudget,
  visible: (team) => team.status === 'approved',
}
