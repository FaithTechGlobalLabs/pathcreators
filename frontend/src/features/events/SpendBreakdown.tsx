import { CoinsIcon } from 'lucide-react'

import { Alert, AlertDescription, AlertTitle } from '../../components/ui/alert'
import { Badge } from '../../components/ui/badge'
import { Button } from '../../components/ui/button'
import { EmptyState } from '../../components/ui/empty-state'
import {
  Table,
  TableBody,
  TableCell,
  TableFooter,
  TableHead,
  TableHeader,
  TableRow,
} from '../../components/ui/table'
import type { EventItem } from './api'
import {
  budget,
  days,
  hours,
  money,
  spendErrorMessage,
  useEventSpend,
  type EventSpend,
  type SpendPrice,
} from './spend'

/**
 * COST-03: what the event's approved teams cost, per team and in total (E13.S3). AI is actual
 * spend from the gateway's usage; design shows "—" until the design gateway exists; hosting,
 * database and builds are estimates for the whole AI access window. Event managers only (the API
 * answers 403 to anyone else).
 */
export function EventSpendBreakdown({ event }: { event: EventItem }) {
  const spend = useEventSpend(event.id)
  if (spend.isPending) {
    return (
      <p role="status" className="text-sm text-muted-foreground">
        Working out what {event.name} costs…
      </p>
    )
  }
  if (spend.isError) {
    return (
      <div className="space-y-2">
        <p role="alert" className="text-sm">
          {spendErrorMessage(spend.error)}
        </p>
        <Button variant="outline" size="sm" onClick={() => void spend.refetch()}>
          Try again
        </Button>
      </div>
    )
  }
  return <SpendView spend={spend.data} />
}

const NOT_YET = '—'

export function SpendView({ spend }: { spend: EventSpend }) {
  const { teams, totals, summary } = spend
  const overCap = teams.filter((t) => t.over_cap)
  return (
    <div className="space-y-4">
      <p className="text-sm text-muted-foreground">
        Spend cap ${spend.spend_cap_usd.toLocaleString('en-US')} per team. If all{' '}
        {spend.max_teams.toLocaleString('en-US')} team places are taken, the event costs at most $
        {spend.budget_line_usd.toLocaleString('en-US')}. Each team's fixed costs from set-up to
        teardown ({hours(spend.window_hours)} of AI access, hosting kept about{' '}
        {days(summary.hosting_hours)}) are about {money(summary.fixed_per_team.total_usd)}, which
        leaves {budget(summary.ai_budget_per_team_usd)} for AI.
      </p>
      {summary.prices_frozen && (
        <p className="text-sm text-muted-foreground">
          AI access has opened, so this event keeps the prices it opened with.
        </p>
      )}
      {spend.estimate && (
        <p className="text-sm">
          <Badge variant="outline">Estimate</Badge>{' '}
          <span className="text-muted-foreground">
            Hosting, database and builds use estimated prices until a FaithTech admin confirms them.
          </span>
        </p>
      )}
      {overCap.length > 0 && (
        <Alert variant="warning" role="note">
          <AlertTitle>
            {overCap.length === 1
              ? `${overCap[0]?.team_name ?? 'One team'} could cost more than the spend cap.`
              : `${String(overCap.length)} teams could cost more than the spend cap.`}
          </AlertTitle>
          <AlertDescription>
            <p>
              Their fixed costs alone are over ${spend.spend_cap_usd} (a bigger database, an early
              approval, or higher prices), so they have no AI budget left. Raise the cap or lower
              their database limit.
            </p>
          </AlertDescription>
        </Alert>
      )}
      {teams.length === 0 ? (
        <EmptyState
          icon={<CoinsIcon />}
          title="No approved teams yet"
          description="Once you approve teams, you’ll see what each one costs here."
        />
      ) : (
        <Table>
          <caption className="sr-only">
            What each approved team costs: AI so far, and estimates for the AI access window
          </caption>
          <TableHeader>
            <TableRow>
              <TableHead>Team</TableHead>
              <TableHead className="text-right">AI so far</TableHead>
              <TableHead className="text-right">Design</TableHead>
              <TableHead className="text-right">Hosting</TableHead>
              <TableHead className="text-right">Database</TableHead>
              <TableHead className="text-right">Builds</TableHead>
              <TableHead className="text-right">Total</TableHead>
              <TableHead className="text-right">Most it can cost (setup to teardown)</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {teams.map((t) => (
              <TableRow key={t.team_id}>
                <TableHead scope="row" className="font-medium">
                  {t.team_name}
                  {t.over_cap && (
                    <>
                      {' '}
                      <Badge variant="warning">Over the cap</Badge>
                    </>
                  )}
                </TableHead>
                <TableCell className="text-right">
                  {money(t.ai_usd)}
                  <span className="block text-xs text-muted-foreground">
                    of {budget(t.ai_budget_usd)}
                  </span>
                </TableCell>
                <TableCell className="text-right">
                  {t.design_usd == null ? NOT_YET : money(t.design_usd)}
                </TableCell>
                <TableCell className="text-right">{money(t.hosting_usd)}</TableCell>
                <TableCell className="text-right">{money(t.database_usd)}</TableCell>
                <TableCell className="text-right">{money(t.ci_usd)}</TableCell>
                <TableCell className="text-right font-medium">{money(t.total_usd)}</TableCell>
                <TableCell className="text-right">{money(t.ceiling_usd)}</TableCell>
              </TableRow>
            ))}
          </TableBody>
          <TableFooter>
            <TableRow>
              <TableHead scope="row">Event total</TableHead>
              <TableCell className="text-right">{money(totals.ai_usd)}</TableCell>
              <TableCell className="text-right">
                {totals.design_usd == null ? NOT_YET : money(totals.design_usd)}
              </TableCell>
              <TableCell className="text-right">{money(totals.hosting_usd)}</TableCell>
              <TableCell className="text-right">{money(totals.database_usd)}</TableCell>
              <TableCell className="text-right">{money(totals.ci_usd)}</TableCell>
              <TableCell className="text-right">{money(totals.total_usd)}</TableCell>
              <TableCell className="text-right">{money(totals.ceiling_usd)}</TableCell>
            </TableRow>
          </TableFooter>
        </Table>
      )}
      <p className="text-xs text-muted-foreground">
        Design shows {NOT_YET} until design searches are metered. AI is updated within minutes;
        hosting and the database are estimated from set-up until they are removed after the event,
        builds for the days AI access is open. The most a team can cost is its AI budget plus those
        estimates, and AI stops there.
      </p>
      <details className="text-sm">
        <summary className="cursor-pointer font-medium">Prices used</summary>
        <PriceList prices={spend.prices} />
      </details>
    </div>
  )
}

function PriceList({ prices }: { prices: SpendPrice[] }) {
  return (
    <ul className="mt-2 space-y-2">
      {prices.map((p) => (
        <li key={p.key}>
          <span className="font-medium">{p.label}:</span> {p.value.toLocaleString('en-US')} {p.unit}{' '}
          {p.estimate ? <Badge variant="outline">Estimate</Badge> : null}
          <span className="block text-xs text-muted-foreground">{p.note ?? p.source}</span>
        </li>
      ))}
    </ul>
  )
}
