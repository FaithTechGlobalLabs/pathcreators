import {
  CalendarPlusIcon,
  CalendarIcon,
  ExternalLinkIcon,
  LayoutDashboardIcon,
  LifeBuoyIcon,
  ListChecksIcon,
  PaletteIcon,
  TerminalIcon,
  UserPlusIcon,
  UsersIcon,
} from 'lucide-react'
import type { ReactNode } from 'react'
import { Link, useLocation } from 'react-router'

import type { SessionUser } from '../../app/auth/session'
import { cn } from '../../components/cn'
import { Badge } from '../../components/ui/badge'
import { Button } from '../../components/ui/button'
import { Card } from '../../components/ui/card'
import { Countdown } from '../../components/ui/countdown'
import { EmptyState } from '../../components/ui/empty-state'
import { ErrorState } from '../../components/ui/error-state'
import { Meter } from '../../components/ui/meter'
import { PageHeader } from '../../components/ui/page-header'
import { Skeleton } from '../../components/ui/skeleton'
import { LiveStatus, type Status } from '../../components/ui/status-dot'
import { focusRing } from '../../components/ui/styles'
import {
  currentEvents,
  useHome,
  type HomeData,
  type HomeManagedEvent,
  type HomeStatusStrip,
  type HomeTeam,
  type NextAction,
} from './api'
import { consoleHref, greeting, INVITE_PEOPLE_PATH } from './format'
import { InviteLinkForm } from './InviteLinkForm'
import {
  AI_BUDGET_METER_TEXT,
  aiAccessLine,
  DEPLOY_STATUS,
  EVENT_PHASE,
  phaseFromApi,
} from '../../lib/status-labels'

function firstName(user: SessionUser): string {
  return user.display_name.trim().split(/\s+/)[0] ?? user.display_name
}

/** `/` for signed-in people: their next step and team, or the events they run. */
export function Dashboard({ user }: { user: SessionUser }) {
  const home = useHome(user, { poll: true })
  const title = `${greeting()}, ${firstName(user)}`

  if (home.isPending) {
    return (
      <div aria-busy="true">
        <PageHeader title={title} description="Getting your page ready." />
        <span className="sr-only" role="status">
          Loading your home page
        </span>
        <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)]">
          <Skeleton className="h-52" />
          <Skeleton className="h-52" />
        </div>
        <Skeleton className="mt-6 h-40" />
      </div>
    )
  }
  if (home.isError) {
    return (
      <>
        <PageHeader title={title} />
        <ErrorState
          headingLevel={2}
          className="py-10 sm:py-12"
          title="We couldn't load your home page"
          reason="PathCreators didn't answer. Check your internet connection, then try again. Your teams and events are still there."
          primaryAction={
            <Button onClick={() => void home.refetch()} busy={home.isFetching}>
              Try again
            </Button>
          }
          secondaryAction={
            <Button asChild variant="outline">
              <Link to="/teams">Go to your teams</Link>
            </Button>
          }
        />
      </>
    )
  }

  const data = home.data
  const manages = data.managed_events !== null
  return (
    <>
      <PageHeader
        title={title}
        description={describe(data)}
        actions={
          manages ? (
            <>
              <Button asChild variant="outline">
                <Link to={INVITE_PEOPLE_PATH}>
                  <UserPlusIcon aria-hidden="true" />
                  Invite people
                </Link>
              </Button>
              <Button asChild>
                <Link to="/events/new">
                  <CalendarPlusIcon aria-hidden="true" />
                  Create event
                </Link>
              </Button>
            </>
          ) : undefined
        }
      />
      <div className="grid gap-12">
        {manages && <ManagedEvents events={data.managed_events ?? []} />}
        {data.team && (
          <TeamSection team={data.team} otherTeams={data.other_teams} headed={manages} />
        )}
        {!data.team && !manages && <NoTeam />}
      </div>
    </>
  )
}

function describe(data: HomeData): string {
  if (data.managed_events !== null) {
    const live = data.managed_events.filter((e) => e.phase !== 'past')
    const needs = live.reduce((sum, e) => sum + e.counts.attention.total, 0)
    if (live.length === 0) return 'No live or upcoming events right now.'
    if (needs === 0) return 'Nothing needs you right now.'
    return `${String(needs)} ${needs === 1 ? 'thing needs' : 'things need'} you across your events.`
  }
  if (data.team) return `${data.team.name} at ${data.team.event.name}`
  return 'Welcome to PathCreators.'
}

/* ------------------------------------------------------------------ builders and leaders */

const NEXT_STEP_TITLE: Record<NextAction['kind'], string> = {
  start_intake: 'Tell your team what you bring',
  continue_intake: 'Finish your intake',
  await_approval: 'Waiting for approval',
  see_decision: 'Your team wasn’t approved',
  connect_creator: 'Connect Creator',
  open_team: 'Time to build',
  get_ready: 'You’re ready for now',
  view_team: 'The event has ended',
}

const NEXT_STEP_TEXT: Record<NextAction['kind'], string> = {
  start_intake:
    'Answer a few short questions about your experience and your laptop. It takes about 3 minutes.',
  continue_intake:
    'You’ve started your intake. Finish the last few questions so your team knows what you’re bringing.',
  await_approval:
    'Your team is registered. The event’s organisers approve teams before the event; you’ll see it here once they have.',
  see_decision:
    'Your team wasn’t approved for this event. The organiser’s reason is on your team page.',
  connect_creator:
    'The event is on. Connect Creator on your laptop so Claude can work in your team’s repository.',
  open_team: 'The event is on. Everything your team needs is on your team page.',
  get_ready: 'You’re set for now. Look at your team page before the event for anything new.',
  view_team: 'This event has ended. Your team page still has your repository and what you made.',
}

function TeamSection({
  team,
  otherTeams,
  headed,
}: {
  team: HomeTeam
  otherTeams: number
  /** Managers also on a team get a heading over it. */
  headed: boolean
}) {
  return (
    <section aria-labelledby="your-team" className="grid gap-4">
      <h2 id="your-team" className={cn('type-h2', !headed && 'sr-only')}>
        Your team
      </h2>
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.5fr)]">
        <NextStep action={team.next_action} />
        <TeamCard team={team} />
      </div>
      <QuickLinks team={team} />
      {otherTeams > 0 && (
        <p className="text-sm text-muted-foreground">
          You’re on {otherTeams} other {otherTeams === 1 ? 'team' : 'teams'} too.{' '}
          <Link
            to="/teams"
            className={cn('rounded-sm text-foreground underline underline-offset-4', focusRing)}
          >
            See all your teams
          </Link>
        </p>
      )}
    </section>
  )
}

function NextStep({ action }: { action: NextAction }) {
  const waiting = action.kind === 'await_approval'
  return (
    <Card className="flex flex-col gap-4 p-6" data-testid="next-step">
      <h3 className="text-sm font-medium text-muted-foreground">Your next step</h3>
      <p className="font-display text-2xl leading-tight font-medium text-foreground">
        {NEXT_STEP_TITLE[action.kind]}
      </p>
      <p className="text-sm leading-6 text-muted-foreground">{NEXT_STEP_TEXT[action.kind]}</p>
      <div className="mt-auto pt-2">
        {waiting ? (
          <Button asChild variant="outline">
            <Link to={action.href}>View your team</Link>
          </Button>
        ) : (
          <Button asChild className="w-full sm:w-auto">
            <Link to={action.href}>{action.label}</Link>
          </Button>
        )}
      </div>
    </Card>
  )
}

const TEAM_STATUS: Record<
  HomeTeam['status'],
  { label: string; variant: 'success' | 'warning' | 'destructive' | 'neutral' }
> = {
  approved: { label: 'Approved', variant: 'success' },
  pending: { label: 'Waiting for approval', variant: 'warning' },
  rejected: { label: 'Not approved', variant: 'destructive' },
  withdrawn: { label: 'Withdrawn', variant: 'neutral' },
}

function eventDate(iso: string, timeZone: string): string {
  try {
    return new Intl.DateTimeFormat('en-GB', {
      weekday: 'short',
      day: 'numeric',
      month: 'short',
      timeZone,
    }).format(new Date(iso))
  } catch {
    return new Date(iso).toDateString()
  }
}

function TeamCard({ team }: { team: HomeTeam }) {
  const status = TEAM_STATUS[team.status]
  // The one phase rule (lib/status-labels), applied by the API: Live, Upcoming or Ended.
  const phase = phaseFromApi(team.event_phase)
  const when =
    phase === 'live'
      ? EVENT_PHASE.live
      : phase === 'upcoming'
        ? `${EVENT_PHASE.upcoming}, ${eventDate(team.event.starts_at, team.event.timezone)}`
        : `${EVENT_PHASE.ended} ${eventDate(team.event.ends_at, team.event.timezone)}`
  return (
    <Card className="grid gap-5 p-6" data-testid="team-card">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="grid min-w-0 gap-1">
          <h3 className="truncate font-display text-2xl leading-tight font-medium">
            <Link
              to={`/teams/${team.id}`}
              className={cn('rounded-sm hover:underline hover:underline-offset-4', focusRing)}
            >
              {team.name}
            </Link>
          </h3>
          <p className="text-sm text-muted-foreground">
            {team.event.name} · {when}
          </p>
        </div>
        <Badge variant={status.variant} dot>
          {status.label}
        </Badge>
      </div>
      <StatusStrip
        strip={team.status_strip}
        approved={team.status === 'approved'}
        timeZone={team.event.timezone}
      />
    </Card>
  )
}

const DEPLOY: Record<HomeStatusStrip['deploy']['state'], { status: Status; label: string }> = {
  live: { status: 'success', label: DEPLOY_STATUS.live },
  deploying: { status: 'running', label: DEPLOY_STATUS.deploying },
  failed: { status: 'failed', label: DEPLOY_STATUS.failed },
  never_deployed: { status: 'idle', label: DEPLOY_STATUS.never_deployed },
}

const ENVIRONMENT: Record<
  HomeStatusStrip['environment']['state'],
  { status: Status; label: string }
> = {
  not_approved: { status: 'idle', label: 'After approval' },
  waiting: { status: 'pending', label: 'Starting soon' },
  setting_up: { status: 'running', label: 'Being set up' },
  ready: { status: 'success', label: 'Ready' },
  problem: { status: 'warning', label: 'Needs attention' },
  closed: { status: 'idle', label: 'Closed' },
}

function hostOf(url: string): string {
  try {
    return new URL(url).host
  } catch {
    return url
  }
}

function StripCell({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid content-start gap-2 bg-card p-4">
      <dt className="text-xs font-medium text-muted-foreground">{label}</dt>
      <dd className="min-w-0 text-sm">{children}</dd>
    </div>
  )
}

/** Deploy, hosting space, AI budget and AI access at a glance. */
function StatusStrip({
  strip,
  approved,
  timeZone,
}: {
  strip: HomeStatusStrip
  approved: boolean
  timeZone: string
}) {
  const later = <span className="text-muted-foreground">After approval</span>
  const deploy = DEPLOY[strip.deploy.state]
  const environment = ENVIRONMENT[strip.environment.state]
  return (
    <dl
      data-testid="status-strip"
      className="grid gap-px overflow-hidden rounded-lg border bg-border sm:grid-cols-2"
    >
      <StripCell label="Your app">
        {approved ? (
          <div className="grid gap-1.5">
            <LiveStatus status={deploy.status}>{deploy.label}</LiveStatus>
            {strip.deploy.app_url && (
              <a
                href={strip.deploy.app_url}
                className={cn(
                  'inline-flex min-w-0 items-center gap-1 rounded-sm text-foreground underline underline-offset-4',
                  focusRing,
                )}
              >
                <span className="truncate">{hostOf(strip.deploy.app_url)}</span>
                <ExternalLinkIcon aria-hidden="true" className="size-3.5 shrink-0" />
              </a>
            )}
          </div>
        ) : (
          later
        )}
      </StripCell>
      <StripCell label="Hosting space and database">
        {approved ? (
          <LiveStatus status={environment.status}>{environment.label}</LiveStatus>
        ) : (
          later
        )}
      </StripCell>
      <StripCell label="AI budget">
        {strip.ai.status !== 'not_set_up' ? (
          <Meter
            label={<span className="sr-only">AI budget used</span>}
            value={strip.ai.percent_used}
            max={100}
            thresholds={{ warn: 80, danger: 100 }}
            stateText={AI_BUDGET_METER_TEXT}
            valueText={`${String(strip.ai.percent_used)}% used`}
          />
        ) : approved ? (
          <span className="text-muted-foreground">Not set up yet</span>
        ) : (
          later
        )}
      </StripCell>
      <StripCell label="AI access">
        <WindowValue window={strip.window} timeZone={timeZone} />
      </StripCell>
    </dl>
  )
}

/** The shared AI access line ("AI open until 18:30", "AI closed"), with the time left. */
function WindowValue({
  window,
  timeZone,
}: {
  window: HomeStatusStrip['window']
  timeZone: string
}) {
  const times = {
    timezone: timeZone,
    starts_at: window.opens_at,
    ends_at: window.closes_at,
    window_opens_at: window.opens_at,
    window_closes_at: window.closes_at,
  }
  const line = aiAccessLine(times)
  if (window.state === 'open') {
    return (
      <span className="grid gap-0.5">
        <span className="font-medium">{line}</span>
        <Countdown long to={window.closes_at} suffix="left" warnBelowMinutes={60} />
      </span>
    )
  }
  if (window.state === 'not_open') {
    return (
      <span className="grid gap-0.5">
        <span className="font-medium">{line}</span>
        <Countdown long to={window.opens_at} suffix="until it opens" />
      </span>
    )
  }
  return <span className="text-muted-foreground">AI closed</span>
}

function QuickLink({ to, icon, children }: { to: string; icon: ReactNode; children: ReactNode }) {
  return (
    <li>
      <Button asChild variant="outline" size="sm">
        <Link to={to}>
          <span aria-hidden="true">{icon}</span>
          {children}
        </Link>
      </Button>
    </li>
  )
}

function QuickLinks({ team }: { team: HomeTeam }) {
  const page = `/teams/${team.id}`
  const past = team.event_phase === 'past'
  return (
    <nav aria-label="Team shortcuts">
      <ul className="flex flex-wrap gap-2">
        <QuickLink to={page} icon={<UsersIcon />}>
          Team page
        </QuickLink>
        {!past && (
          <QuickLink to={`${page}#section-readiness`} icon={<ListChecksIcon />}>
            Your checklist
          </QuickLink>
        )}
        {!past && team.is_builder && team.status === 'approved' && (
          <QuickLink to={`${page}#section-install-claude`} icon={<TerminalIcon />}>
            Install Creator
          </QuickLink>
        )}
        {!past && team.status === 'approved' && (
          <QuickLink to={`${page}#section-inspiration`} icon={<PaletteIcon />}>
            Design inspiration
          </QuickLink>
        )}
        {/* Any team still taking part can ask for help, approved or not (#24). */}
        {!past && team.status !== 'withdrawn' && (
          <QuickLink to={`${page}#section-get-help`} icon={<LifeBuoyIcon />}>
            Get help
          </QuickLink>
        )}
      </ul>
    </nav>
  )
}

/** Router state the invite page leaves after a participant invite (#19). */
interface WelcomeState {
  welcome?: { event: string | null }
}

function NoTeam() {
  const welcome = (useLocation().state as WelcomeState | null)?.welcome
  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)]">
      <EmptyState
        headingLevel={2}
        icon={<UsersIcon />}
        title={
          welcome
            ? 'Welcome. Next: register a team, or open a team link from your leader'
            : 'You’re not on a team yet'
        }
        description={
          welcome
            ? `You’re in${welcome.event ? ` for ${welcome.event}` : ''}, but not on a team yet. Leading a team? Register it. Joining one? Open the link your team leader sends you, or paste it here.`
            : 'Open the invite link your team leader sent you to join their team. Leading a team yourself? Register it for an event that’s open.'
        }
        action={
          <Button asChild variant={welcome ? 'default' : 'outline'}>
            <Link to="/teams#register">Register a team</Link>
          </Button>
        }
      />
      <InviteLinkForm />
    </div>
  )
}

/* ---------------------------------------------------------------- managers and admins */

function phaseBadge(event: HomeManagedEvent) {
  const phase = phaseFromApi(event.phase)
  if (phase === 'live') {
    return (
      <Badge variant="success" dot>
        {EVENT_PHASE.live}
      </Badge>
    )
  }
  if (phase === 'upcoming') {
    return (
      <Badge variant="info">
        {EVENT_PHASE.upcoming}, {eventDate(event.starts_at, event.timezone)}
      </Badge>
    )
  }
  return (
    <Badge variant="neutral">
      {EVENT_PHASE.ended} {eventDate(event.ends_at, event.timezone)}
    </Badge>
  )
}

function plural(n: number, one: string, many: string): string {
  return `${String(n)} ${n === 1 ? one : many}`
}

function AttentionChips({ event }: { event: HomeManagedEvent }) {
  if (event.phase === 'past') return <span />
  const { pending_approvals: pending, open_help_requests: help } = event.counts.attention
  const alerts = event.alerts ?? 0
  if (pending + help + alerts === 0) {
    return <span className="text-sm text-muted-foreground">Nothing needs you</span>
  }
  return (
    <ul aria-label="Needs you" className="flex flex-wrap gap-1.5">
      {pending > 0 && (
        <li>
          <Badge variant="warning">{plural(pending, 'team to approve', 'teams to approve')}</Badge>
        </li>
      )}
      {help > 0 && (
        <li>
          <Badge variant="info">{plural(help, 'open help request', 'open help requests')}</Badge>
        </li>
      )}
      {alerts > 0 && (
        <li>
          <Badge variant="destructive">{plural(alerts, 'alert', 'alerts')}</Badge>
        </li>
      )}
    </ul>
  )
}

function ManagedEvents({ events: all }: { events: HomeManagedEvent[] }) {
  const events = currentEvents(all)
  const ended = all.length - events.length
  return (
    <section aria-labelledby="your-events" className="grid gap-4">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <h2 id="your-events" className="type-h2">
          Events you run
        </h2>
        <Link
          to="/events"
          className={cn(
            'rounded-sm text-sm text-muted-foreground underline underline-offset-4 hover:text-foreground',
            focusRing,
          )}
        >
          All events
        </Link>
      </div>
      {events.length === 0 ? (
        <EmptyState
          icon={<CalendarIcon />}
          title={ended > 0 ? 'No live or upcoming events' : 'No events yet'}
          description={
            ended > 0
              ? 'Your past events are under All events. Create an event to open registration for teams.'
              : 'Create an event to open registration for teams.'
          }
          action={
            <Button asChild>
              <Link to="/events/new">Create event</Link>
            </Button>
          }
        />
      ) : (
        <Card className="overflow-hidden p-0">
          <ul className="divide-y" data-testid="managed-events">
            {events.slice(0, 8).map((event) => (
              <li
                key={event.id}
                className="grid gap-3 p-4 sm:p-5 md:grid-cols-[minmax(0,1.3fr)_minmax(0,1.5fr)_auto] md:items-center md:gap-6"
              >
                <div className="grid min-w-0 gap-1.5">
                  <h3 className="type-h3 truncate">
                    <Link
                      to={event.href}
                      className={cn(
                        'rounded-sm hover:underline hover:underline-offset-4',
                        focusRing,
                      )}
                    >
                      {event.name}
                    </Link>
                  </h3>
                  <div className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
                    {phaseBadge(event)}
                    {event.phase !== 'past' && (
                      <span>
                        {plural(event.counts.teams.approved, 'team approved', 'teams approved')}
                      </span>
                    )}
                  </div>
                </div>
                <AttentionChips event={event} />
                {event.phase !== 'past' ? (
                  <Button
                    asChild
                    variant="outline"
                    size="sm"
                    className="justify-self-start md:justify-self-end"
                  >
                    <Link to={consoleHref(event.id)}>
                      <LayoutDashboardIcon aria-hidden="true" />
                      Open console<span className="sr-only"> for {event.name}</span>
                    </Link>
                  </Button>
                ) : (
                  <Button
                    asChild
                    variant="ghost"
                    size="sm"
                    className="justify-self-start md:justify-self-end"
                  >
                    <Link to={event.href}>
                      View event<span className="sr-only">: {event.name}</span>
                    </Link>
                  </Button>
                )}
              </li>
            ))}
          </ul>
        </Card>
      )}
    </section>
  )
}
