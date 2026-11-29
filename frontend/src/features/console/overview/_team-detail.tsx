import { SettingsIcon } from 'lucide-react'
import { useId, useState, type ReactNode } from 'react'

import { Badge } from '../../../components/ui/badge'
import { Button } from '../../../components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '../../../components/ui/dialog'
import {
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '../../../components/ui/table'
import { useEventAccess, type TeamAccess } from '../../events/api'
import { useTeamRepository, type InviteStatus, type TeamRepository } from '../../team-repo/api'
import {
  isStuck,
  useEnvironments,
  type Environment,
  type Environments,
} from '../panels/_team-environments-api'
import { ActionStatus } from './_action-status-view'
import { TeamActivity } from './_audit-log-view'
import {
  ApproveAction,
  CreateRepoAction,
  ProvisionAction,
  QuotaAction,
  RejectAction,
  ReprovisionAction,
  RestoreAction,
  ResendInviteAction,
  RetrySetupAction,
  SuspendAction,
  type TeamRef,
} from './_team-actions'
import { STAGE_LABELS, type EventOverview, type TeamOverview } from './_team-overview-api'

/**
 * The actions that fit a team's row in the overview, most urgent first: decide a waiting team,
 * retry a failed setup, create a missing repository. Everything else is in "Manage".
 */
export function TeamRowActions({
  team,
  overview,
}: {
  team: TeamOverview
  overview: EventOverview
}) {
  const ref: TeamRef = { id: team.team_id, name: team.team_name }
  const eventId = overview.event_id
  return (
    <div className="flex w-56 min-w-56 flex-col gap-1">
      <div className="flex flex-wrap gap-1">
        {team.team_status === 'pending' && (
          <>
            <ApproveAction eventId={eventId} team={ref} />
            <RejectAction eventId={eventId} team={ref} />
          </>
        )}
        {team.stage === 'failed' && <RetrySetupAction eventId={eventId} team={ref} />}
        {team.stage === 'awaiting_repo' && !team.repo.requested && (
          <CreateRepoAction eventId={eventId} team={ref} />
        )}
        <TeamDetailDialog team={team} overview={overview} />
      </div>
      <ActionStatus id={team.team_id} />
    </div>
  )
}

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

function Section({ title, children }: { title: string; children: ReactNode }) {
  const id = useId()
  return (
    <section aria-labelledby={id} className="space-y-2">
      <h3 id={id} className="font-semibold">
        {title}
      </h3>
      {children}
    </section>
  )
}

/** "Manage": one team's every action, its members and its recent activity. */
export function TeamDetailDialog({
  team,
  overview,
}: {
  team: TeamOverview
  overview: EventOverview
}) {
  const [open, setOpen] = useState(false)
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant="ghost" size="sm" aria-label={`Manage ${team.team_name}`}>
          <SettingsIcon aria-hidden="true" />
          Manage
        </Button>
      </DialogTrigger>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-4xl">
        <DialogHeader>
          <DialogTitle>{team.team_name}</DialogTitle>
          <DialogDescription>
            {STAGE_LABELS[team.stage]}. Every action asks first, and is kept in the audit log.
          </DialogDescription>
        </DialogHeader>
        {open && <TeamDetail team={team} overview={overview} />}
      </DialogContent>
    </Dialog>
  )
}

function TeamDetail({ team, overview }: { team: TeamOverview; overview: EventOverview }) {
  const eventId = overview.event_id
  const access = useEventAccess(eventId)
  const environments = useEnvironments(eventId)
  const approved = team.team_status === 'approved'
  const repo = useTeamRepository(team.team_id, approved)
  const teamAccess = access.data?.teams.find((t) => t.team_id === team.team_id)
  return (
    <div className="space-y-6">
      <ActionStatus id={team.team_id} className="text-sm" />
      <Section title="Actions">
        <TeamActionBar
          team={team}
          eventId={eventId}
          environments={environments.data}
          access={teamAccess}
          repo={repo.data}
        />
      </Section>
      <Section title="Members">
        {access.isPending ? (
          <p role="status" className="text-sm text-muted-foreground">
            Loading members…
          </p>
        ) : !teamAccess ? (
          <p className="text-sm text-muted-foreground">We couldn’t load this team’s members.</p>
        ) : (
          <Members team={team} eventId={eventId} access={teamAccess} repo={repo.data} />
        )}
      </Section>
      <Section title="Recent activity">
        <TeamActivity
          eventId={eventId}
          teamId={team.team_id}
          teamName={team.team_name}
          timeZone={overview.event_timezone}
        />
      </Section>
    </div>
  )
}

/** Every team action that applies right now (OPS-02), each asking for confirmation. */
export function TeamActionBar({
  team,
  eventId,
  environments,
  access,
  repo,
}: {
  team: TeamOverview
  eventId: string
  environments?: Environments
  access?: TeamAccess
  repo?: TeamRepository
}) {
  const ref: TeamRef = { id: team.team_id, name: team.team_name }
  const env: Environment | undefined = environments?.environments.find(
    (e) => e.team_id === team.team_id,
  )
  const waiting = environments?.approved_without_environment.some((w) => w.team_id === team.team_id)
  const approved = team.team_status === 'approved'
  const paused = access?.suspension != null
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap gap-2">
        {team.team_status === 'pending' && (
          <>
            <ApproveAction eventId={eventId} team={ref} />
            <RejectAction eventId={eventId} team={ref} />
          </>
        )}
        {approved && waiting && <ProvisionAction eventId={eventId} team={ref} />}
        {env?.parts.some(isStuck) && <RetrySetupAction eventId={eventId} team={ref} />}
        {env && env.parts.length > 0 && (
          <ReprovisionAction eventId={eventId} team={ref} parts={env.parts} />
        )}
        {repo && (repo.stage === 'can_create' || repo.stage === 'failed') && (
          <CreateRepoAction eventId={eventId} team={ref} />
        )}
        {approved &&
          (paused ? (
            <RestoreAction eventId={eventId} team={ref} />
          ) : (
            <SuspendAction eventId={eventId} team={ref} />
          ))}
        {approved && (
          <QuotaAction eventId={eventId} team={ref} available={team.ai.status !== 'not_set_up'} />
        )}
      </div>
      {paused && (
        <p className="text-sm">
          <Badge variant="warning">AI paused</Badge> Nobody on {team.team_name} can use Claude Code
          until you restore it.
        </p>
      )}
      {!approved && team.team_status !== 'pending' && (
        <p className="text-sm text-muted-foreground">
          {team.team_name} isn’t approved, so there is nothing to set up.
        </p>
      )}
    </div>
  )
}

function Members({
  team,
  eventId,
  access,
  repo,
}: {
  team: TeamOverview
  eventId: string
  access: TeamAccess
  repo?: TeamRepository
}) {
  const ref: TeamRef = { id: team.team_id, name: team.team_name }
  const invites = new Map(repo?.members.map((m) => [m.user_id, m]))
  const captionId = useId()
  return (
    <div
      role="region"
      aria-labelledby={captionId}
      tabIndex={0}
      className="overflow-x-auto rounded-md border"
    >
      <table className="w-full text-sm">
        <caption id={captionId} className="sr-only">
          Members of {team.team_name}
        </caption>
        <TableHeader>
          <TableRow className="hover:bg-transparent">
            <TableHead>Name</TableHead>
            <TableHead>Role</TableHead>
            <TableHead>GitHub invite</TableHead>
            <TableHead>AI access</TableHead>
            <TableHead>Actions</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {access.members.map((m) => {
            const invite = invites.get(m.user_id)
            const member = { user_id: m.user_id, display_name: m.display_name }
            return (
              <TableRow key={m.user_id} className="align-top">
                <TableCell className="font-medium">{m.display_name}</TableCell>
                <TableCell>
                  {m.role === 'leader' ? 'Leader' : 'Member'}
                  <span className="block text-xs text-muted-foreground">
                    {m.is_builder ? 'Builder' : 'On the web'}
                  </span>
                </TableCell>
                <TableCell>
                  {invite ? (
                    INVITE_WORDS[invite.status]
                  ) : (
                    <span className="text-muted-foreground">—</span>
                  )}
                </TableCell>
                <TableCell>
                  {!m.is_builder ? (
                    <span className="text-muted-foreground">Not a builder</span>
                  ) : m.suspension ? (
                    <Badge variant="warning">Paused</Badge>
                  ) : access.suspension ? (
                    'Paused with the team'
                  ) : (
                    'Can use AI'
                  )}
                </TableCell>
                <TableCell>
                  <div className="flex flex-wrap gap-1">
                    {m.is_builder &&
                      (m.suspension ? (
                        <RestoreAction eventId={eventId} team={ref} member={member} />
                      ) : (
                        <SuspendAction eventId={eventId} team={ref} member={member} />
                      ))}
                    {invite?.can_resend && (
                      <ResendInviteAction eventId={eventId} team={ref} member={member} />
                    )}
                  </div>
                </TableCell>
              </TableRow>
            )
          })}
        </TableBody>
      </table>
    </div>
  )
}
