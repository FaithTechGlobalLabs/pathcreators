import { CheckCircle2Icon, UsersIcon } from 'lucide-react'
import { useId } from 'react'

import { cn } from '../../../components/cn'
import { Badge } from '../../../components/ui/badge'
import { Button } from '../../../components/ui/button'
import { EmptyState } from '../../../components/ui/empty-state'
import { Progress } from '../../../components/ui/progress'
import { focusRing } from '../../../components/ui/styles'
import {
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '../../../components/ui/table'
import type { EventItem } from '../../events/api'
import { useConsoleEvent } from '../layout/console-event'
import {
  DEVICE_LABELS,
  errorMessage,
  FLAG_LABELS,
  FLAG_VARIANTS,
  formatWhen,
  label,
  MISSING_LABELS,
  plural,
  ROLE_LABELS,
  SKILL_LABELS,
  SUPPORT_LABELS,
  TEAM_STATUS_LABELS,
  useIntakeSummary,
  type Count,
  type FlaggedMember,
  type IntakeSummary,
  type TeamSummary,
} from './_intake-summary-api'

/**
 * The console's first screen (E05.S3, INT-04): who is coming to the chosen event. Totals, the
 * people who need a nudge and why (a missing GitHub username first), each team, and the mix of
 * experience, laptops and roles, so the organiser can prepare support and chase gaps.
 */
export function IntakeSummaryOverview() {
  const { status, event, retry } = useConsoleEvent()
  if (status === 'loading') {
    return (
      <p role="status" className="text-muted-foreground">
        Loading your events…
      </p>
    )
  }
  if (status === 'error') {
    return (
      <div className="space-y-2">
        <p role="alert">We couldn’t load your events. Try again in a minute.</p>
        <Button variant="outline" size="sm" onClick={retry}>
          Try again
        </Button>
      </div>
    )
  }
  if (!event) {
    return (
      <p className="text-muted-foreground">
        You don’t manage any events yet, so there is nobody to show. Ask a FaithTech admin if you
        think you should manage one.
      </p>
    )
  }
  return <EventIntakeSummary key={event.id} event={event} />
}

function EventIntakeSummary({ event }: { event: EventItem }) {
  const summary = useIntakeSummary(event.id)
  if (summary.isPending) {
    return (
      <p role="status" className="text-muted-foreground">
        Loading who is coming to {event.name}…
      </p>
    )
  }
  if (summary.isError) {
    return (
      <div className="space-y-2">
        <p role="alert">{errorMessage(summary.error)}</p>
        <Button variant="outline" size="sm" onClick={() => void summary.refetch()}>
          Try again
        </Button>
      </div>
    )
  }
  return <SummaryView summary={summary.data} />
}

function reminderText(summary: IntakeSummary): string {
  const { reminders } = summary
  if (!reminders.enabled) return 'Intake reminders are off.'
  const days = reminders.days_before.map(String).join(' and ')
  const when = reminders.next_at
    ? ` The next one goes out ${formatWhen(reminders.next_at, summary.event_timezone)}.`
    : ' There are no more before the event.'
  return `Reminders go out ${days} days before, to everyone who hasn’t finished.${when}`
}

export function SummaryView({ summary }: { summary: IntakeSummary }) {
  const { totals, teams } = summary
  return (
    <div className="space-y-8">
      <p className="text-muted-foreground">
        {summary.event_name} starts {formatWhen(summary.event_starts_at, summary.event_timezone)}.{' '}
        {reminderText(summary)}
      </p>
      {totals.members === 0 ? (
        <EmptyState
          icon={<UsersIcon />}
          title="No teams yet"
          description="When teams register and fill in their intake, you’ll see who is coming here."
        />
      ) : (
        <>
          <Totals summary={summary} />
          <NeedsNudge teams={teams} />
          <TeamsTable teams={teams} />
          <div className="grid gap-6 md:grid-cols-2 xl:grid-cols-4">
            <MixList title="Experience" items={totals.skill} labels={SKILL_LABELS} />
            <MixList title="Laptops" items={totals.device_family} labels={DEVICE_LABELS} />
            <MixList title="Laptop support" items={totals.device_support} labels={SUPPORT_LABELS} />
            <MixList
              title="What they’d like to do"
              items={totals.roles}
              labels={ROLE_LABELS}
              total={totals.members}
              note="People can pick more than one."
            />
          </div>
        </>
      )}
    </div>
  )
}

function Totals({ summary }: { summary: IntakeSummary }) {
  const { totals, teams } = summary
  const tiles = [
    { term: 'Teams', value: String(teams.length), detail: null },
    {
      term: 'People',
      value: String(totals.members),
      detail: `${plural(totals.builders, 'builder')}, ${plural(totals.participants, 'participant')}`,
    },
    {
      term: 'Intakes done',
      value: `${String(totals.status.complete)} of ${String(totals.members)}`,
      detail: `${String(totals.status.in_progress)} started, ${String(totals.status.not_started)} not started`,
    },
    {
      term: 'No GitHub username',
      value: String(totals.github.missing),
      detail:
        totals.github.unverified > 0 ? `${String(totals.github.unverified)} not confirmed` : null,
    },
    { term: 'Need a nudge', value: String(totals.flagged_members), detail: null },
  ]
  return (
    <dl className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">
      {tiles.map((t) => (
        <div key={t.term} className="rounded-lg border p-3">
          <dt className="text-sm text-muted-foreground">{t.term}</dt>
          <dd className="font-display text-2xl font-medium">{t.value}</dd>
          {t.detail && <dd className="text-sm text-muted-foreground">{t.detail}</dd>}
        </div>
      ))}
    </dl>
  )
}

function NeedsNudge({ teams }: { teams: TeamSummary[] }) {
  const headingId = useId()
  const flagged = teams.filter((t) => t.flagged.length > 0)
  return (
    <div className="space-y-3">
      <h3 id={headingId} className="text-lg font-semibold">
        Who needs a nudge
      </h3>
      {flagged.length === 0 ? (
        <p className="flex items-center gap-2">
          <CheckCircle2Icon aria-hidden="true" className="size-5 shrink-0" />
          Everyone has finished their intake. Nothing to chase.
        </p>
      ) : (
        <ul aria-labelledby={headingId} className="space-y-4">
          {flagged.map((team) => (
            <li key={team.team_id} className="rounded-lg border p-3">
              <h4 className="font-semibold">
                {team.team_name}{' '}
                <span className="text-sm font-normal text-muted-foreground">
                  ({label(TEAM_STATUS_LABELS, team.team_status)})
                </span>
              </h4>
              <ul className="mt-2 divide-y" aria-label={`People in ${team.team_name} to nudge`}>
                {team.flagged.map((m) => (
                  <FlaggedRow key={m.user_id} member={m} />
                ))}
              </ul>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

function FlaggedRow({ member }: { member: FlaggedMember }) {
  const missing = member.missing
    .filter((f) => f !== 'github_username')
    .map((f) => label(MISSING_LABELS, f))
  const who = `${member.is_builder ? 'Builder' : 'Participant'}${member.is_leader ? ', team leader' : ''}`
  return (
    <li className="flex flex-col gap-2 py-2 sm:flex-row sm:items-start sm:justify-between">
      <div>
        <p className="font-medium break-words">{member.display_name}</p>
        <p className="text-sm text-muted-foreground">
          {who}
          {missing.length > 0 && `. Still to answer: ${missing.join(', ')}`}
        </p>
      </div>
      <ul className="flex flex-wrap gap-1" aria-label={`What ${member.display_name} needs`}>
        {member.flags.map((flag) => (
          <li key={flag}>
            <Badge variant={FLAG_VARIANTS[flag]}>{FLAG_LABELS[flag]}</Badge>
          </li>
        ))}
      </ul>
    </li>
  )
}

function TeamsTable({ teams }: { teams: TeamSummary[] }) {
  const headingId = useId()
  return (
    <div className="space-y-3">
      <h3 id={headingId} className="text-lg font-semibold">
        Teams
      </h3>
      {/* Our own scroll box (not <Table>'s): on a phone the table scrolls sideways, so the box
          must take keyboard focus to be scrollable without a mouse (axe). */}
      <div
        role="region"
        aria-labelledby={headingId}
        tabIndex={0}
        className={cn('relative w-full overflow-x-auto rounded-md', focusRing)}
      >
        <table aria-labelledby={headingId} className="w-full caption-bottom text-sm">
          <TableHeader>
            <TableRow>
              <TableHead>Team</TableHead>
              <TableHead>Status</TableHead>
              <TableHead>People</TableHead>
              <TableHead>Intakes done</TableHead>
              <TableHead>No GitHub username</TableHead>
              <TableHead>Need a nudge</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {teams.map((t) => (
              <TableRow key={t.team_id}>
                <TableHead scope="row" className="font-medium break-words">
                  {t.team_name}
                </TableHead>
                <TableCell>{label(TEAM_STATUS_LABELS, t.team_status)}</TableCell>
                <TableCell>
                  {t.mix.members}{' '}
                  <span className="text-muted-foreground">
                    ({t.mix.builders} building, {t.mix.participants} joining)
                  </span>
                </TableCell>
                <TableCell>
                  {t.mix.status.complete} of {t.mix.members}
                </TableCell>
                <TableCell>{t.mix.github.missing}</TableCell>
                <TableCell>{t.mix.flagged_members}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </table>
      </div>
    </div>
  )
}

function MixList({
  title,
  items,
  labels,
  total,
  note,
}: {
  title: string
  items: Count[]
  labels: Record<string, string>
  total?: number
  note?: string
}) {
  const headingId = useId()
  const max = total ?? items.reduce((sum, c) => sum + c.count, 0)
  return (
    <div className="space-y-2">
      <h3 id={headingId} className="font-semibold">
        {title}
      </h3>
      {note && <p className="text-sm text-muted-foreground">{note}</p>}
      <ul aria-labelledby={headingId} className="space-y-2">
        {items.map((c) => {
          const name = label(labels, c.key)
          return (
            <li key={c.key} className="space-y-1">
              <div className="flex justify-between gap-2 text-sm">
                <span>{name}</span>
                <span className="tabular-nums">{c.count}</span>
              </div>
              <Progress
                value={c.count}
                max={Math.max(max, 1)}
                className="h-2"
                aria-label={`${name}: ${String(c.count)} of ${String(max)}`}
              />
            </li>
          )
        })}
      </ul>
    </div>
  )
}
