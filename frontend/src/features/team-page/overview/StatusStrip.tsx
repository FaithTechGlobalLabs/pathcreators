import {
  AppWindowIcon,
  ClockIcon,
  ExternalLinkIcon,
  ListChecksIcon,
  SparklesIcon,
  type LucideIcon,
} from 'lucide-react'
import type { ReactNode } from 'react'

import { cn } from '../../../components/cn'
import { buttonVariants } from '../../../components/ui/button-variants'
import { CopyButton } from '../../../components/ui/copy-button'
import { Countdown } from '../../../components/ui/countdown'
import { Meter } from '../../../components/ui/meter'
import { Progress } from '../../../components/ui/progress'
import { Skeleton } from '../../../components/ui/skeleton'
import { LiveStatus, StatusDot, type Status } from '../../../components/ui/status-dot'
import type { Readiness } from '../../readiness/api'
import { ENVIRONMENT_LABELS } from '../../readiness/copy'
import type { TeamRepository } from '../../team-repo/api'
import type { Team } from '../../teams/api'
import { inZone } from '../sections/ai-access-times'
import {
  APP_STATE,
  LIMIT_NAMES,
  safeUrl,
  type TeamAIUsage,
  type TeamDeployments,
  type TeamWindow,
} from '../sections/_status-api'
import { SectionLink } from '../layout/SectionLink'
import { AI_BUDGET_METER_TEXT } from '../../../lib/status-labels'

const ENV_STATUS: Record<Readiness['environment'], Status> = {
  not_approved: 'idle',
  waiting: 'pending',
  setting_up: 'running',
  ready: 'success',
  problem: 'warning',
  closed: 'idle',
}

const time = (iso: string, timeZone: string) =>
  new Intl.DateTimeFormat('en-GB', { timeZone, hour: '2-digit', minute: '2-digit' }).format(
    new Date(iso),
  )

/** One card of the strip: an icon and a title, the status, and a link to the details. */
function StatusCard({
  icon: Icon,
  title,
  details,
  children,
  testId,
}: {
  icon: LucideIcon
  title: string
  /** The section with the whole story. */
  details: { section: string; label: string }
  children: ReactNode
  testId: string
}) {
  return (
    <div data-testid={testId} className="flex min-w-0 flex-col gap-3 rounded-lg border bg-card p-4">
      <div className="flex items-center gap-2">
        <Icon aria-hidden="true" className="size-4 text-muted-foreground" />
        <h3 className="type-h4 text-foreground">{title}</h3>
      </div>
      <div className="grid flex-1 content-start gap-2.5 text-sm">{children}</div>
      <SectionLink
        to={details.section}
        className="w-fit text-sm text-muted-foreground no-underline hover:text-foreground hover:underline"
      >
        {details.label}
      </SectionLink>
    </div>
  )
}

function CardSkeleton() {
  return (
    <div aria-hidden="true" className="grid gap-3 rounded-lg border bg-card p-4">
      <Skeleton className="h-4 w-24" />
      <Skeleton className="h-6 w-32" />
      <Skeleton className="h-4 w-full" />
    </div>
  )
}

function AppCard({ team, deploys }: { team: Team; deploys: TeamDeployments }) {
  const state = APP_STATE[deploys.state]
  const url = safeUrl(deploys.app_url)
  const { latest, live } = deploys
  const zone = team.event.timezone
  return (
    <StatusCard
      icon={AppWindowIcon}
      title="Your app"
      details={{ section: 'deployments', label: 'Deploy history' }}
      testId="status-app"
    >
      <LiveStatus status={state.status}>{state.label}</LiveStatus>
      {url ? (
        <div className="flex min-w-0 items-center gap-1">
          <span className="min-w-0 flex-1 truncate font-mono text-[0.8125rem]" title={url}>
            {url.replace(/^https:\/\//, '').replace(/\/$/, '')}
          </span>
          <CopyButton value={url} label="Copy your app's address" copiedMessage="Address copied" />
          {live && (
            <a
              href={url}
              target="_blank"
              rel="noopener noreferrer"
              className={buttonVariants({ variant: 'ghost', size: 'icon-sm' })}
            >
              <ExternalLinkIcon aria-hidden="true" />
              <span className="sr-only">Open your app (opens in a new tab)</span>
            </a>
          )}
        </div>
      ) : (
        <p className="text-muted-foreground">Your web address is being set up.</p>
      )}
      {latest && (
        <p className="text-muted-foreground">
          {deploys.state === 'failed' ? (
            <>
              Commit <code className="font-mono">{latest.short_sha}</code>{' '}
              {latest.status === 'stalled' ? 'stopped' : 'failed'} at{' '}
              {time(latest.started_at, zone)}
              {live && (
                <>
                  . Still showing <code className="font-mono">{live.short_sha}</code>
                </>
              )}
            </>
          ) : (
            <>
              Commit <code className="font-mono">{latest.short_sha}</code> at{' '}
              {time(latest.started_at, zone)}
            </>
          )}
        </p>
      )}
    </StatusCard>
  )
}

function AiCard({ usage }: { usage: TeamAIUsage }) {
  const money = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' })
  return (
    <StatusCard
      icon={SparklesIcon}
      title="AI budget"
      details={{ section: 'ai-budget', label: 'All three limits' }}
      testId="status-ai"
    >
      {usage.status === 'not_set_up' ? (
        <p className="text-muted-foreground">{usage.message}</p>
      ) : (
        <>
          <Meter
            label={`${usage.limiting ? LIMIT_NAMES[usage.limiting] : 'Budget'} (closest limit)`}
            value={usage.percent_used}
            max={100}
            valueText={`${String(usage.percent_used)}% used`}
            thresholds={{ warn: 80, danger: 100 }}
            stateText={AI_BUDGET_METER_TEXT}
          />
          <p className="text-muted-foreground tabular-nums">
            {money.format(usage.used_usd)} of {money.format(usage.budget_usd)} spent (
            {usage.budget_percent_used}%)
          </p>
        </>
      )}
    </StatusCard>
  )
}

function WindowCard({ window }: { window: TeamWindow }) {
  const zone = window.timezone
  return (
    <StatusCard
      icon={ClockIcon}
      title="AI access"
      details={{ section: 'ai-access', label: 'Opening times' }}
      testId="status-window"
    >
      {window.state === 'open' && (
        <>
          <p className="type-h2 text-foreground">
            <Countdown
              long
              to={window.closes_at}
              suffix="left"
              endedText="Closing now"
              warnBelowMinutes={30}
            />
          </p>
          <p className="text-muted-foreground">Closes {inZone(window.closes_at, zone)}</p>
        </>
      )}
      {window.state === 'upcoming' && (
        <>
          <p className="type-h2 text-foreground">
            <Countdown long to={window.opens_at} suffix="to go" endedText="Opening now" />
          </p>
          <p className="text-muted-foreground">Opens {inZone(window.opens_at, zone)}</p>
        </>
      )}
      {window.state === 'closed' && (
        <>
          <p className="type-h2 text-foreground">
            {window.closed_early ? 'Closed early' : 'Closed'}
          </p>
          <p className="text-muted-foreground">{inZone(window.closes_at, zone)}</p>
        </>
      )}
    </StatusCard>
  )
}

function SetupCard({
  readiness,
  repository,
}: {
  readiness: Readiness
  repository: TeamRepository | undefined
}) {
  const all = readiness.done === readiness.total
  const repo = repository?.stage === 'ready' ? repository.repository : null
  return (
    <StatusCard
      icon={ListChecksIcon}
      title="Setup"
      details={{ section: 'readiness', label: 'Your checklist' }}
      testId="status-setup"
    >
      <div className="grid gap-1.5">
        <p className="font-medium tabular-nums">
          {readiness.done} of {readiness.total} done
        </p>
        <Progress
          value={readiness.done}
          max={readiness.total}
          size="sm"
          tone={all ? 'success' : 'default'}
          aria-label={`Checklist: ${String(readiness.done)} of ${String(readiness.total)} done`}
        />
      </div>
      <p className="flex items-center gap-2">
        <StatusDot status={ENV_STATUS[readiness.environment]} />
        <span>
          <span className="text-muted-foreground">Hosting: </span>
          {readiness.environment === 'problem'
            ? 'Needs attention'
            : ENVIRONMENT_LABELS[readiness.environment]}
        </span>
      </p>
      {repo?.full_name && (
        <div className="flex min-w-0 items-center gap-1">
          <span className="min-w-0 flex-1 truncate font-mono text-[0.8125rem]">
            {repo.full_name}
          </span>
          <CopyButton
            value={repo.full_name}
            label="Copy the repository name"
            copiedMessage="Repository name copied"
          />
          {safeUrl(repo.url) && (
            <a
              href={safeUrl(repo.url) ?? undefined}
              target="_blank"
              rel="noopener noreferrer"
              className={buttonVariants({ variant: 'ghost', size: 'icon-sm' })}
            >
              <ExternalLinkIcon aria-hidden="true" />
              <span className="sr-only">Open the repository on GitHub (opens in a new tab)</span>
            </a>
          )}
        </div>
      )}
    </StatusCard>
  )
}

export interface StatusStripData {
  team: Team
  deploys: { data?: TeamDeployments; isPending: boolean; enabled: boolean }
  usage: { data?: TeamAIUsage; isPending: boolean; enabled: boolean }
  window: { data?: TeamWindow; isPending: boolean; enabled: boolean }
  readiness: { data?: Readiness; isPending: boolean; enabled: boolean }
  repository?: TeamRepository
}

/**
 * The team at a glance (audit T-01, T-03): the app, the AI budget with the limit that binds,
 * the AI window counting down, and setup. Each card links to its section for the whole story.
 * A card whose data isn't there (not approved yet, not a member) is left out.
 */
export function StatusStrip({ data }: { data: StatusStripData }) {
  const { team } = data
  const card = <T,>(
    source: { data?: T; isPending: boolean; enabled: boolean },
    render: (value: T) => ReactNode,
    key: string,
  ) => {
    if (!source.enabled) return null
    if (source.isPending) return <CardSkeleton key={key} />
    return source.data === undefined ? null : <div key={key}>{render(source.data)}</div>
  }
  const cards = [
    card(data.deploys, (d) => <AppCard team={team} deploys={d} />, 'app'),
    card(data.usage, (u) => <AiCard usage={u} />, 'ai'),
    card(data.window, (w) => <WindowCard window={w} />, 'window'),
    card(data.readiness, (r) => <SetupCard readiness={r} repository={data.repository} />, 'setup'),
  ].filter(Boolean)
  if (cards.length === 0) return null
  const loading = [data.deploys, data.usage, data.window, data.readiness].some(
    (s) => s.enabled && s.isPending,
  )
  return (
    <section aria-labelledby="at-a-glance" aria-busy={loading || undefined}>
      <h2 id="at-a-glance" className="sr-only">
        Your team at a glance
      </h2>
      <div
        className={cn(
          'grid gap-3 sm:grid-cols-2',
          cards.length >= 4 ? 'lg:grid-cols-4' : cards.length === 3 ? 'lg:grid-cols-3' : '',
          '[&>div]:grid',
        )}
      >
        {cards}
      </div>
    </section>
  )
}
