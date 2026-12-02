import { Alert, AlertDescription, AlertTitle } from '../../components/ui/alert'
import { Badge } from '../../components/ui/badge'
import type { EventItem } from './api'
import { budget, days, hours, money } from './spend'

/**
 * COST-01 on the event page: what each team costs besides AI (hosting and its database from
 * set-up until they are removed after the event, builds while AI access is open, design searches)
 * and the AI budget the spend cap leaves. Saving refuses a cap below the fixed costs plus the
 * minimum AI budget; this shows the numbers behind that, and warns when a later price change
 * means the cap no longer covers them.
 */
export function SpendSummary({ event }: { event: EventItem }) {
  const { spend } = event
  const fixed = spend.fixed_per_team
  const cap = event.spend_cap_usd
  const rows: { label: string; value: number; hint: string }[] = [
    { label: 'Hosting', value: fixed.hosting_usd, hint: `about ${days(spend.hosting_hours)}` },
    { label: 'Database', value: fixed.database_usd, hint: `about ${days(spend.database_hours)}` },
    {
      label: 'Builds (CI)',
      value: fixed.ci_usd,
      hint: `${hours(spend.window_hours)} of AI access`,
    },
  ]
  if (fixed.design_usd > 0)
    rows.push({ label: 'Design searches', value: fixed.design_usd, hint: 'for the event' })
  // The share of the cap each part takes, for the bar (fixed costs first, AI budget last).
  const share = (value: number) => `${String(Math.max(0, Math.min(100, (value / cap) * 100)))}%`
  return (
    <section aria-labelledby="spend-heading" className="grid gap-3">
      <div className="flex flex-wrap items-center gap-3">
        <h2 id="spend-heading" className="type-h3">
          Spend per team
        </h2>
        {spend.estimate && <Badge variant="outline">Estimate</Badge>}
      </div>
      {!spend.within_cap && (
        <Alert variant="warning" role="note">
          <AlertTitle>The spend cap no longer covers each team's fixed costs.</AlertTitle>
          <AlertDescription>
            <p>
              Prices have gone up since this event was set up, so teams have less than the $
              {spend.min_ai_budget_usd} minimum AI budget left. Raise the spend cap to at least $
              {spend.minimum_cap_usd.toLocaleString('en-US')}.
            </p>
          </AlertDescription>
        </Alert>
      )}
      <p className="max-w-prose text-sm text-muted-foreground">
        Each team's spend cap pays for its hosting (about {days(spend.hosting_hours)}, from set-up
        until its app is removed), its database (about {days(spend.database_hours)}) and its builds
        while AI access is open ({hours(spend.window_hours)}). What is left is the team's AI budget.
      </p>
      <div className="grid gap-4 rounded-lg border bg-card p-card-dense">
        <div aria-hidden="true" className="flex h-2 w-full overflow-hidden rounded-full bg-muted">
          <span
            className="h-full bg-muted-foreground/60"
            style={{ width: share(fixed.total_usd) }}
          />
          <span
            className="h-full bg-success"
            style={{ width: share(Math.max(0, spend.ai_budget_per_team_usd)) }}
          />
        </div>
        <dl className="grid gap-2 text-sm">
          {rows.map((row) => (
            <div key={row.label} className="flex items-baseline justify-between gap-4">
              <dt className="text-muted-foreground">
                {row.label} <span className="text-xs">({row.hint})</span>
              </dt>
              <dd className="tabular-nums">{money(row.value)}</dd>
            </div>
          ))}
          <div className="flex items-baseline justify-between gap-4 border-t pt-2">
            <dt className="text-muted-foreground">Fixed costs</dt>
            <dd className="font-medium tabular-nums">{money(fixed.total_usd)}</dd>
          </div>
          <div className="flex items-baseline justify-between gap-4">
            <dt className="flex items-center gap-2 text-muted-foreground">
              <span aria-hidden="true" className="size-2 rounded-full bg-success" />
              AI budget
            </dt>
            <dd className="font-medium tabular-nums" data-testid="ai-budget">
              {budget(spend.ai_budget_per_team_usd)} of the ${cap.toLocaleString('en-US')} cap
            </dd>
          </div>
        </dl>
      </div>
      {spend.prices_frozen && (
        <p className="text-sm text-muted-foreground" data-testid="prices-frozen">
          AI access has opened, so this event keeps the prices it opened with.
        </p>
      )}
      {spend.estimate && (
        <p className="text-sm text-muted-foreground">
          Hosting, database and build prices are estimates from last known list prices until a
          FaithTech admin confirms them.
        </p>
      )}
    </section>
  )
}
