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
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="text-lg font-semibold">Spend per team</h2>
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
      <p className="text-sm text-muted-foreground">
        Each team's spend cap pays for its hosting (about {days(spend.hosting_hours)}, from set-up
        until its app is removed), its database (about {days(spend.database_hours)}) and its builds
        while AI access is open ({hours(spend.window_hours)}). What is left is the team's AI budget.
      </p>
      <dl className="grid grid-cols-[max-content_1fr] gap-x-6 gap-y-2">
        <dt className="text-muted-foreground">Hosting</dt>
        <dd>{money(fixed.hosting_usd)}</dd>
        <dt className="text-muted-foreground">Database</dt>
        <dd>{money(fixed.database_usd)}</dd>
        <dt className="text-muted-foreground">Builds (CI)</dt>
        <dd>{money(fixed.ci_usd)}</dd>
        {fixed.design_usd > 0 && (
          <>
            <dt className="text-muted-foreground">Design searches</dt>
            <dd>{money(fixed.design_usd)}</dd>
          </>
        )}
        <dt className="text-muted-foreground">Fixed costs</dt>
        <dd className="font-medium">{money(fixed.total_usd)}</dd>
        <dt className="text-muted-foreground">AI budget</dt>
        <dd className="font-medium" data-testid="ai-budget">
          {budget(spend.ai_budget_per_team_usd)} of the $
          {event.spend_cap_usd.toLocaleString('en-US')} cap
        </dd>
      </dl>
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
    </div>
  )
}
