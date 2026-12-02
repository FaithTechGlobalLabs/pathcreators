import {
  ChevronLeftIcon,
  ChevronRightIcon,
  ExternalLinkIcon,
  GitBranchIcon,
  ScrollTextIcon,
} from 'lucide-react'
import { useId, type ReactNode } from 'react'
import { Link } from 'react-router'

import { cn } from '../../../components/cn'
import { Avatar } from '../../../components/ui/avatar'
import { Badge } from '../../../components/ui/badge'
import { Button } from '../../../components/ui/button'
import { EmptyState } from '../../../components/ui/empty-state'
import { Meter } from '../../../components/ui/meter'
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from '../../../components/ui/sheet'
import { SkeletonText } from '../../../components/ui/skeleton'
import { LiveStatus, type Status } from '../../../components/ui/status-dot'
import { focusRing } from '../../../components/ui/styles'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '../../../components/ui/tabs'
import { useTabParam } from '../../../components/ui/use-tab-param'
import { formatAllowance, formatCost } from '../../../lib/money'
import { useEventAccess, type TeamAccess } from '../../events/api'
import { useTeamRepository, type InviteStatus, type TeamRepository } from '../../team-repo/api'
import { useTeam } from '../../teams/api'
import { sectionHref } from '../layout/console-event'
import { RowMenu } from '../layout/_row-menu'
import {
  isStuck,
  PART_STATE,
  useEnvironments,
  type Environment,
  type Environments,
  type Part,
} from '../panels/_team-environments-api'
import { ActionButton, type ActionDef } from './_action-dialog'
import { useOpenAction } from './_action-status'
import { ActionStatus } from './_action-status-view'
import { useTeamQuota } from './_actions-api'
import { TeamActivity } from './_audit-log-view'
import {
  approveAction,
  createRepoAction,
  provisionAction,
  quotaAction,
  rejectAction,
  reprovisionAction,
  resendInviteAction,
  restoreAction,
  retrySetupAction,
  suspendAction,
  useActionContext,
  type TeamRef,
} from './_team-action-defs'
import {
  ago,
  ATTENTION_LABELS,
  ATTENTION_VARIANTS,
  limitText,
  LIMITING_LABELS,
  megabytes,
  STAGE_LABELS,
  STAGE_STATUS,
  type Attention,
  type EventOverview,
  type TeamOverview,
} from './_team-overview-api'
import { AI_BUDGET_METER_TEXT, DEPLOY_STATUS } from '../../../lib/status-labels'

const TABS = ['overview', 'members', 'quota', 'setup', 'activity'] as const

const INVITE_WORDS: Record<InviteStatus, string> = {
  no_username: 'No GitHub username',
  username_unconfirmed: 'Username not confirmed',
  not_invited: 'Not invited yet',
  pending: 'Invited, waiting',
  accepted: 'Accepted',
  expired: 'Invitation expired',
  failed: 'Invitation failed',
  removed_on_github: 'Removed on GitHub',
  removing: 'Being removed',
  account_gone: 'GitHub account gone',
}

const PART_STATUS: Record<Part['state'], Status> = {
  succeeded: 'success',
  failed: 'failed',
  in_progress: 'running',
  retrying: 'warning',
  pending: 'pending',
}

/** The team row's button, to give focus back to when the drawer closes. */
function rowButton(name: string): HTMLElement | undefined {
  return Array.from(document.querySelectorAll<HTMLElement>('[data-slot="data-table"] button')).find(
    (b) => b.textContent.trim() === name,
  )
}

/**
 * One team in a side drawer (C-05), opened from the teams table (`?team=<id>`) so the table
 * stays in view: what needs attention first, each with its fix, then members, quota, setup and
 * activity in tabs. ‹ › step through the teams in the table's order. Every action asks first
 * and is kept in the audit log. On a phone the drawer fills the screen.
 */
export function TeamDrawer({
  overview,
  teams,
  openId,
  onOpen,
}: {
  overview: EventOverview
  /** The teams in the table's order, for ‹ ›. */
  teams: TeamOverview[]
  openId: string | null
  onOpen: (id: string | null) => void
}) {
  const team = overview.teams.find((t) => t.team_id === openId)
  return (
    <Sheet
      open={team !== undefined}
      onOpenChange={(open) => {
        if (!open) onOpen(null)
      }}
    >
      {team && (
        <SheetContent
          size="xl"
          closeLabel={`Close ${team.team_name}`}
          onCloseAutoFocus={(e) => {
            const button = rowButton(team.team_name)
            if (button) {
              e.preventDefault()
              button.focus()
            }
          }}
        >
          <TeamDetail team={team} overview={overview} teams={teams} onOpen={onOpen} />
        </SheetContent>
      )}
    </Sheet>
  )
}

function TeamDetail({
  team,
  overview,
  teams,
  onOpen,
}: {
  team: TeamOverview
  overview: EventOverview
  teams: TeamOverview[]
  onOpen: (id: string | null) => void
}) {
  const eventId = overview.event_id
  const access = useEventAccess(eventId)
  const environments = useEnvironments(eventId)
  const approved = team.team_status === 'approved'
  const repo = useTeamRepository(team.team_id, approved)
  const teamAccess = access.data?.teams.find((t) => t.team_id === team.team_id)
  const [tab, setTab] = useTabParam('overview', TABS)
  const ctx = useActionContext()
  const ref: TeamRef = { id: team.team_id, name: team.team_name, builders: team.members.builders }
  const props = { eventId, team: ref }
  const env = environments.data?.environments.find((e) => e.team_id === team.team_id)
  const paused = teamAccess?.suspension != null

  const index = teams.findIndex((t) => t.team_id === team.team_id)
  const previous = index > 0 ? teams[index - 1] : undefined
  const next = index >= 0 && index < teams.length - 1 ? teams[index + 1] : undefined

  // The one or two things most worth doing now are buttons; the rest go in "⋯" (C-09).
  const primary: ActionDef[] = []
  const more: { def: ActionDef; destructive: boolean }[] = []
  if (team.team_status === 'pending') {
    primary.push(approveAction(ctx, props))
    more.push({ def: rejectAction(ctx, props), destructive: true })
  }
  if (team.stage === 'failed' || env?.parts.some(isStuck)) {
    primary.push(retrySetupAction(ctx, props))
  }
  if (approved) {
    primary.push({
      ...quotaAction(ctx, { ...props, available: team.ai.status !== 'not_set_up' }),
      variant: primary.length === 0 ? 'default' : 'outline',
    })
    if (environments.data?.approved_without_environment.some((w) => w.team_id === team.team_id)) {
      more.push({ def: provisionAction(ctx, props), destructive: false })
    }
    if (repo.data && (repo.data.stage === 'can_create' || repo.data.stage === 'failed')) {
      more.push({ def: createRepoAction(ctx, props), destructive: false })
    }
    if (env && env.parts.length > 0) {
      more.push({ def: reprovisionAction(ctx, { ...props, parts: env.parts }), destructive: false })
    }
    more.push(
      paused
        ? { def: restoreAction(ctx, props), destructive: false }
        : { def: suspendAction(ctx, props), destructive: true },
    )
  }
  const openAction = useOpenAction()

  return (
    <>
      <SheetHeader className="gap-3">
        <div className="flex items-start justify-between gap-3">
          <div className="grid min-w-0 gap-1.5">
            <SheetTitle className="break-words">{team.team_name}</SheetTitle>
            <SheetDescription asChild>
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                <LiveStatus status={STAGE_STATUS[team.stage]}>
                  {STAGE_LABELS[team.stage]}
                </LiveStatus>
                {paused && <Badge variant="warning">AI paused</Badge>}
                <span>
                  {team.members.total === 1 ? '1 member' : `${String(team.members.total)} members`}
                </span>
                {team.repo.url && (
                  <a
                    href={team.repo.url}
                    target="_blank"
                    rel="noreferrer"
                    className={cn(
                      'inline-flex items-center gap-1 text-link underline-offset-4 hover:underline',
                      focusRing,
                    )}
                  >
                    Repository
                    <ExternalLinkIcon aria-hidden="true" className="size-3.5" />
                    <span className="sr-only">(opens in a new tab)</span>
                  </a>
                )}
                <Link
                  to={`/teams/${team.team_id}`}
                  className={cn('text-link underline-offset-4 hover:underline', focusRing)}
                >
                  Team page
                </Link>
              </div>
            </SheetDescription>
          </div>
          <div className="flex shrink-0 items-center gap-1">
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label={previous ? `Previous team: ${previous.team_name}` : 'Previous team'}
              disabled={!previous}
              onClick={() => {
                if (previous) onOpen(previous.team_id)
              }}
            >
              <ChevronLeftIcon aria-hidden="true" />
            </Button>
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label={next ? `Next team: ${next.team_name}` : 'Next team'}
              disabled={!next}
              onClick={() => {
                if (next) onOpen(next.team_id)
              }}
            >
              <ChevronRightIcon aria-hidden="true" />
            </Button>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {primary.map((def) => (
            <ActionButton key={def.label} action={def} />
          ))}
          <RowMenu
            label={`More actions for ${team.team_name}`}
            variant="outline"
            text="More"
            items={more.map(({ def, destructive }) => ({
              label: `${def.label}…`,
              destructive,
              disabled: def.disabled,
              onSelect: () => {
                openAction(def)
              },
            }))}
          />
        </div>
        <ActionStatus id={team.team_id} className="text-sm" />
        {!approved && team.team_status !== 'pending' && (
          <p className="text-sm text-muted-foreground">
            {team.team_name} isn’t approved, so there is nothing to set up.
          </p>
        )}
      </SheetHeader>
      <Tabs value={tab} onValueChange={setTab} className="min-h-0 flex-1 gap-0 overflow-y-auto">
        <TabsList
          aria-label={`${team.team_name} details`}
          className="sticky top-0 z-10 shrink-0 bg-surface-raised px-3"
        >
          <TabsTrigger value="overview">Overview</TabsTrigger>
          <TabsTrigger value="members">Members</TabsTrigger>
          <TabsTrigger value="quota">Quota</TabsTrigger>
          <TabsTrigger value="setup">Repo and deploy</TabsTrigger>
          <TabsTrigger value="activity">Activity</TabsTrigger>
        </TabsList>
        <div className="shrink-0 px-5 py-5">
          <TabsContent value="overview" className="grid gap-6">
            <OverviewTab team={team} overview={overview} props={props} onTab={setTab} />
          </TabsContent>
          <TabsContent value="members">
            {access.isPending ? (
              <SkeletonText lines={4} />
            ) : !teamAccess ? (
              <p className="text-sm text-muted-foreground">We couldn’t load this team’s members.</p>
            ) : (
              <Members eventId={eventId} team={ref} access={teamAccess} repo={repo.data} />
            )}
          </TabsContent>
          <TabsContent value="quota">
            <QuotaTab team={team} approved={approved} />
          </TabsContent>
          <TabsContent value="setup">
            <SetupTab
              team={team}
              overview={overview}
              environments={environments.data}
              repo={repo.data}
            />
          </TabsContent>
          <TabsContent value="activity">
            <TeamActivity
              eventId={eventId}
              teamId={team.team_id}
              teamName={team.team_name}
              timeZone={overview.event_timezone}
            />
          </TabsContent>
        </div>
      </Tabs>
    </>
  )
}

function Heading({ id, children }: { id: string; children: ReactNode }) {
  return (
    <h3 id={id} className="text-sm font-semibold text-foreground">
      {children}
    </h3>
  )
}

function TextLink({ to, children }: { to: string; children: ReactNode }) {
  return (
    <Link to={to} className={cn('text-sm text-link underline underline-offset-4', focusRing)}>
      {children}
    </Link>
  )
}

/** What to do about each reason a team needs attention: a button where we can act here. */
function AttentionFix({
  reason,
  team,
  overview,
  props,
  onTab,
}: {
  reason: Attention
  team: TeamOverview
  overview: EventOverview
  props: { eventId: string; team: TeamRef }
  onTab: (tab: string) => void
}) {
  const ctx = useActionContext()
  const tabButton = (tab: string, label: string) => (
    <Button
      variant="link"
      className="text-sm"
      onClick={() => {
        onTab(tab)
      }}
    >
      {label}
    </Button>
  )
  switch (reason) {
    case 'awaiting_approval':
      return <ActionButton action={{ ...approveAction(ctx, props), variant: 'outline' }} />
    case 'provisioning_failed':
      return <ActionButton action={{ ...retrySetupAction(ctx, props), variant: 'outline' }} />
    case 'budget_high':
      return (
        <ActionButton
          action={{
            ...quotaAction(ctx, { ...props, available: team.ai.status !== 'not_set_up' }),
            variant: 'outline',
          }}
        />
      )
    case 'no_repo':
      return team.repo.requested ? null : (
        <ActionButton action={{ ...createRepoAction(ctx, props), variant: 'outline' }} />
      )
    case 'help_open':
      return <TextLink to={sectionHref('help', overview.event_id)}>Open the help inbox</TextLink>
    case 'database_near_limit':
      return (
        <TextLink to={sectionHref('environments', overview.event_id)}>See the database</TextLink>
      )
    case 'usernames_missing':
      return <TextLink to={sectionHref('people', overview.event_id)}>See who is missing</TextLink>
    case 'invites_failed':
    case 'invites_pending':
    case 'builders_not_onboarded':
      return tabButton('members', 'See members')
    case 'repo_problem':
    case 'deploy_failed':
    case 'no_deploy':
      return tabButton('setup', 'See repo and deploy')
  }
}

function OverviewTab({
  team,
  overview,
  props,
  onTab,
}: {
  team: TeamOverview
  overview: EventOverview
  props: { eventId: string; team: TeamRef }
  onTab: (tab: string) => void
}) {
  const attentionId = useId()
  const usageId = useId()
  const factsId = useId()
  const help = team.help.open + team.help.in_progress
  return (
    <>
      <section aria-labelledby={attentionId} className="grid gap-2">
        <Heading id={attentionId}>Needs attention</Heading>
        {team.attention.length === 0 ? (
          <p className="text-sm text-muted-foreground">Nothing: {team.team_name} is on track.</p>
        ) : (
          <ul className="grid divide-y rounded-lg border">
            {team.attention.map((reason) => (
              <li
                key={reason}
                className="flex flex-wrap items-center justify-between gap-2 px-3 py-2.5"
              >
                <Badge variant={ATTENTION_VARIANTS[reason]}>{ATTENTION_LABELS[reason]}</Badge>
                <AttentionFix
                  reason={reason}
                  team={team}
                  overview={overview}
                  props={props}
                  onTab={onTab}
                />
              </li>
            ))}
          </ul>
        )}
      </section>
      <section aria-labelledby={usageId} className="grid gap-4">
        <Heading id={usageId}>Usage</Heading>
        {team.ai.status === 'not_set_up' ? (
          <p className="text-sm text-muted-foreground">AI isn’t set up for this team yet.</p>
        ) : (
          <Meter
            label="AI usage"
            value={team.ai.percent_used}
            max={100}
            valueText={`${String(team.ai.percent_used)}% ${LIMITING_LABELS[team.ai.limiting ?? 'budget'] ?? ''} (${formatCost(team.ai.used_usd)} of ${formatAllowance(team.ai.budget_usd)})`}
            thresholds={{ warn: 80, danger: 100 }}
            stateText={AI_BUDGET_METER_TEXT}
          />
        )}
        {team.database && team.database.bytes !== null && (
          <Meter
            label="Database"
            value={team.database.bytes / (1024 * 1024)}
            max={team.database.limit_mb}
            valueText={`${megabytes(team.database.bytes)} of ${limitText(team.database.limit_mb)}`}
            thresholds={{ warn: team.database.limit_mb * 0.8, danger: team.database.limit_mb }}
          />
        )}
        <Meter
          label="Intake"
          value={team.intake.complete}
          max={Math.max(team.intake.total, 1)}
          valueText={`${String(team.intake.complete)} of ${String(team.intake.total)} done`}
          thresholds={{}}
        />
      </section>
      <section aria-labelledby={factsId} className="grid gap-2">
        <Heading id={factsId}>At a glance</Heading>
        <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-6 gap-y-2 text-sm">
          <dt className="text-muted-foreground">Members</dt>
          <dd>
            {team.members.builders} building, {team.members.participants} on the web
          </dd>
          <dt className="text-muted-foreground">Builders signed in</dt>
          <dd>
            {team.onboarding.builders === 0
              ? 'No builders'
              : `${String(team.onboarding.onboarded)} of ${String(team.onboarding.builders)} with Creator`}
          </dd>
          <dt className="text-muted-foreground">GitHub invites</dt>
          <dd>
            {team.invites.invited === 0
              ? 'None sent'
              : `${String(team.invites.accepted)} of ${String(team.invites.invited)} accepted`}
          </dd>
          <dt className="text-muted-foreground">Last deploy</dt>
          <dd>
            {team.last_deploy
              ? `${team.last_deploy.status === 'succeeded' ? 'Succeeded' : team.last_deploy.status === 'failed' ? DEPLOY_STATUS.failed : DEPLOY_STATUS.deploying}, ${ago(team.last_deploy.finished_at ?? team.last_deploy.started_at, overview.generated_at)}`
              : DEPLOY_STATUS.never_deployed}
          </dd>
          <dt className="text-muted-foreground">Help</dt>
          <dd>
            {help === 0 ? (
              'None open'
            ) : (
              <TextLink to={sectionHref('help', overview.event_id)}>
                {help === 1 ? '1 open request' : `${String(help)} open requests`}
              </TextLink>
            )}
          </dd>
        </dl>
      </section>
    </>
  )
}

function Members({
  eventId,
  team,
  access,
  repo,
}: {
  eventId: string
  team: TeamRef
  access: TeamAccess
  repo?: TeamRepository
}) {
  const ctx = useActionContext()
  const openAction = useOpenAction()
  const invites = new Map(repo?.members.map((m) => [m.user_id, m]))
  // GitHub photos come with the team itself (cached with its page); initials until then.
  const detail = useTeam(team.id)
  const photos = new Map(detail.data?.members.map((m) => [m.user_id, m.avatar_url]))
  if (access.members.length === 0) {
    return <p className="text-sm text-muted-foreground">Nobody has joined {team.name} yet.</p>
  }
  return (
    <ul aria-label={`Members of ${team.name}`} className="grid divide-y rounded-lg border">
      {access.members.map((m) => {
        const invite = invites.get(m.user_id)
        const member = { user_id: m.user_id, display_name: m.display_name }
        const props = { eventId, team, member }
        const actions: { def: ActionDef; destructive: boolean }[] = []
        if (m.is_builder) {
          actions.push(
            m.suspension
              ? { def: restoreAction(ctx, props), destructive: false }
              : { def: suspendAction(ctx, props), destructive: true },
          )
        }
        if (invite?.can_resend) {
          actions.push({ def: resendInviteAction(ctx, props), destructive: false })
        }
        return (
          <li key={m.user_id} className="flex items-start gap-3 px-3 py-3">
            <Avatar name={m.display_name} src={photos.get(m.user_id)} size="sm" />
            <div className="grid min-w-0 flex-1 gap-0.5 text-sm">
              <p className="font-medium break-words text-foreground">
                {m.display_name}
                {m.role === 'leader' && (
                  <Badge variant="neutral" className="ml-2 align-middle">
                    Leader
                  </Badge>
                )}
              </p>
              <p className="text-muted-foreground">
                {m.is_builder ? 'Builder' : 'On the web'}
                {invite && ` · GitHub: ${INVITE_WORDS[invite.status]}`}
              </p>
              {m.is_builder && (
                <p>
                  {m.suspension ? (
                    <Badge variant="warning">Paused</Badge>
                  ) : access.suspension ? (
                    'AI paused with the team'
                  ) : (
                    <span className="text-muted-foreground">Can use AI</span>
                  )}
                </p>
              )}
            </div>
            <RowMenu
              label={`Actions for ${m.display_name}`}
              items={actions.map(({ def, destructive }) => ({
                label: def.accessibleLabel ?? def.label,
                destructive,
                onSelect: () => {
                  openAction(def)
                },
              }))}
            />
          </li>
        )
      })}
    </ul>
  )
}

function QuotaTab({ team, approved }: { team: TeamOverview; approved: boolean }) {
  const quota = useTeamQuota(team.team_id, approved)
  if (!approved) {
    return (
      <p className="text-sm text-muted-foreground">
        {team.team_name} gets an AI quota once it is approved.
      </p>
    )
  }
  if (quota.isPending) return <SkeletonText lines={5} />
  if (quota.isError || !quota.data.set_up) {
    return (
      <p className="text-sm text-muted-foreground">
        {team.team_name} has no AI quota yet. Teams get one when they are approved.
      </p>
    )
  }
  const q = quota.data
  const rows: [string, string][] = [
    ['Budget', `${formatAllowance(q.budget_usd)} (at most ${formatAllowance(q.max_budget_usd)})`],
    [
      'Tokens',
      `${q.used_tokens.toLocaleString('en-US')} of ${q.token_limit.toLocaleString('en-US')}`,
    ],
    [
      'Requests',
      `${q.used_requests.toLocaleString('en-US')} of ${q.request_limit.toLocaleString('en-US')}`,
    ],
    ['Requests per minute', String(q.rate_per_minute)],
    ['Burst', String(q.burst)],
    ['Requests at once', String(q.max_concurrent)],
  ]
  return (
    <div className="grid gap-5">
      <Meter
        label="AI budget used"
        value={q.used_usd}
        max={Math.max(q.budget_usd, 0.01)}
        valueText={`${formatCost(q.used_usd)} of ${formatAllowance(q.budget_usd)}`}
        thresholds={{ warn: q.budget_usd * 0.8, danger: q.budget_usd }}
        stateText={AI_BUDGET_METER_TEXT}
      />
      <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-6 gap-y-2 text-sm">
        {rows.map(([label, value]) => (
          <div key={label} className="contents">
            <dt className="text-muted-foreground">{label}</dt>
            <dd className="tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>
      <p className="text-sm text-muted-foreground">
        {q.source === 'manual'
          ? 'Changed by hand: it no longer follows the event’s defaults.'
          : 'Follows the event’s defaults.'}
      </p>
    </div>
  )
}

function SetupTab({
  team,
  overview,
  environments,
  repo,
}: {
  team: TeamOverview
  overview: EventOverview
  environments?: Environments
  repo?: TeamRepository
}) {
  const repoId = useId()
  const partsId = useId()
  const deployId = useId()
  const env: Environment | undefined = environments?.environments.find(
    (e) => e.team_id === team.team_id,
  )
  return (
    <div className="grid gap-6">
      <section aria-labelledby={repoId} className="grid gap-2">
        <Heading id={repoId}>Repository</Heading>
        {team.repo.created && team.repo.url ? (
          <a
            href={team.repo.url}
            target="_blank"
            rel="noreferrer"
            className={cn(
              'inline-flex w-fit items-center gap-2 text-sm text-link underline underline-offset-4',
              focusRing,
            )}
          >
            <GitBranchIcon aria-hidden="true" className="size-4" />
            {repo?.repository?.full_name ?? 'On GitHub'}
            <span className="sr-only">(opens in a new tab)</span>
          </a>
        ) : (
          <p className="text-sm text-muted-foreground">
            {team.repo.requested ? 'Being created.' : 'Not created yet.'}
          </p>
        )}
        {team.repo.problem && <Badge variant="destructive">Last sync failed</Badge>}
      </section>
      <section aria-labelledby={partsId} className="grid gap-2">
        <Heading id={partsId}>Hosting space and database</Heading>
        {!env || env.parts.length === 0 ? (
          <p className="text-sm text-muted-foreground">Nothing set up yet.</p>
        ) : (
          <ul className="grid divide-y rounded-lg border">
            {env.parts.map((part) => (
              <li key={part.part} className="grid gap-1 px-3 py-2.5 text-sm">
                <span className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-medium">{part.title}</span>
                  <LiveStatus status={PART_STATUS[part.state]}>
                    {PART_STATE[part.state].label}
                  </LiveStatus>
                </span>
                {isStuck(part) && part.last_error && (
                  <span className="break-words text-muted-foreground">{part.last_error}</span>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>
      <section aria-labelledby={deployId} className="grid gap-2">
        <Heading id={deployId}>Last deploy</Heading>
        {team.last_deploy ? (
          <p className="flex flex-wrap items-center gap-2 text-sm">
            <LiveStatus
              status={
                team.last_deploy.status === 'succeeded'
                  ? 'success'
                  : team.last_deploy.status === 'failed'
                    ? 'failed'
                    : 'running'
              }
            >
              {team.last_deploy.status === 'succeeded'
                ? 'Succeeded'
                : team.last_deploy.status === 'failed'
                  ? 'Failed'
                  : 'In progress'}
            </LiveStatus>
            <span className="text-muted-foreground">
              {ago(
                team.last_deploy.finished_at ?? team.last_deploy.started_at,
                overview.generated_at,
              )}
            </span>
            <a
              href={team.last_deploy.log_url}
              target="_blank"
              rel="noreferrer"
              className={cn(
                'inline-flex items-center gap-1 text-link underline underline-offset-4',
                focusRing,
              )}
            >
              <ScrollTextIcon aria-hidden="true" className="size-3.5" />
              Deploy log
              <span className="sr-only">(opens in a new tab)</span>
            </a>
          </p>
        ) : (
          <EmptyState
            title="Not deployed yet"
            headingLevel={4}
            description="The team’s app goes live the first time they push to their repository."
            className="p-5"
          />
        )}
      </section>
    </div>
  )
}
