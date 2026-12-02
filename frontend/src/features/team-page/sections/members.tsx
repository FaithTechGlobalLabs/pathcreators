import { type QueryClient } from '@tanstack/react-query'
import {
  CheckIcon,
  CrownIcon,
  EyeIcon,
  LockIcon,
  LogOutIcon,
  MailIcon,
  SendIcon,
  UserMinusIcon,
  UsersIcon,
  XIcon,
} from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { useNavigate } from 'react-router'

import { Alert } from '../../../components/ui/alert'
import { Avatar } from '../../../components/ui/avatar'
import { Badge } from '../../../components/ui/badge'
import { Button } from '../../../components/ui/button'
import { Checkbox } from '../../../components/ui/checkbox'
import {
  DataTable,
  type DataTableColumn,
  type DataTableRowAction,
} from '../../../components/ui/data-table'
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '../../../components/ui/dialog'
import { EmptyState } from '../../../components/ui/empty-state'
import {
  Sheet,
  SheetBody,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from '../../../components/ui/sheet'
import { toast } from '../../../components/ui/toast'
import { useMediaQuery } from '../../../components/ui/use-media-query'
import { useNow } from '../../events/phase'
import { useMyIntake, useTeamIntakes, type MemberIntake } from '../../intake/api'
import { isFlagged } from '../../intake/device'
import { roleLabels, skillLabel, STATUS_LABELS, STATUS_VARIANTS } from '../../intake/labels'
import {
  repoErrorMessage,
  repositoryQueryKey,
  resendInvite,
  useTeamRepository,
  type MemberInvite,
} from '../../team-repo/api'
import { INVITE_STATUS } from '../../team-repo/status'
import {
  cancelInvite,
  errorMessage,
  freshJoinLinkQueryKey,
  invitesQueryKey,
  makeLeader,
  MY_TEAMS_QUERY_KEY,
  OPEN_EVENTS_QUERY_KEY,
  removeMember,
  setBuilder,
  useFreshJoinLink,
  useInvites,
  useTeam,
  type FreshJoinLink,
  type Invite,
  type Member,
  type Team,
} from '../../teams/api'
import { useTeamUpdate } from '../../teams/useTeamUpdate'
import type { TeamPageSection, TeamPageSectionProps } from '../registry'
import { InviteDialog, JoinLinkField } from './_invite-dialog'

/** One row of the members table: a person on the team, or an email invite not yet accepted. */
type Row =
  | {
      kind: 'member'
      id: string
      member: Member
      intake?: MemberIntake
      github?: MemberInvite
    }
  | { kind: 'invite'; id: string; invite: Invite }

type Pending = { kind: 'leader' | 'remove' | 'leave'; member: Member } | null

/** "5 Dec", in the event's time zone. */
const shortDay = (iso: string, timeZone: string) =>
  new Intl.DateTimeFormat('en-GB', { timeZone, day: 'numeric', month: 'short' }).format(
    new Date(iso),
  )

/**
 * After a member change (builder flag, removal, hand-over), the intake statuses, the intake
 * count and the GitHub column depend on who is on the team and who builds: refetch them.
 */
function refreshMemberData(client: QueryClient, teamId: string) {
  void client.invalidateQueries({ queryKey: ['intake', teamId] })
  void client.invalidateQueries({ queryKey: repositoryQueryKey(teamId) })
}

const rowName = (row: Row) => (row.kind === 'member' ? row.member.display_name : row.invite.email)

/**
 * "Your team" (REG-03, REG-05, audit E-12/E-13, T-09): everyone on the team in ONE table, with
 * their role, whether they build, their intake and their GitHub invitation; email invites not
 * yet accepted are rows marked Pending. Actions are in each row's menu; "Invite teammate" is
 * in the header. Cards on phones.
 */
function Members({ teamId }: TeamPageSectionProps) {
  const team = useTeam(teamId).data
  const manage = Boolean(team?.permissions.manage)
  const onTeam = team !== undefined && team.my_role !== 'viewer'
  // An event manager who is also on the team gets the manager view (the intake API says so).
  const mine = useMyIntake(teamId, onTeam)
  const seesEveryone =
    team?.my_role === 'leader' || team?.my_role === 'viewer' || mine.data?.viewer === 'manager'
  const invites = useInvites(teamId, manage)
  const intakes = useTeamIntakes(teamId, Boolean(team) && seesEveryone)
  const repository = useTeamRepository(teamId, team?.status === 'approved')
  const [problem, setProblem] = useState<string | null>(null)
  const [pending, setPending] = useState<Pending>(null)
  const [answers, setAnswers] = useState<MemberIntake | null>(null)
  if (!team) return null

  const builders = team.members.filter((m) => m.is_builder).length
  const intakeOf = new Map(intakes.data?.members.map((m) => [m.user_id, m]))
  const githubOf = new Map(repository.data?.members.map((m) => [m.user_id, m]))
  const rows: Row[] = [
    ...team.members.map((member): Row => ({
      kind: 'member',
      id: member.user_id,
      member,
      intake: intakeOf.get(member.user_id),
      github: githubOf.get(member.user_id),
    })),
    ...(invites.data?.invites ?? []).map((invite): Row => ({
      kind: 'invite',
      id: `invite-${invite.id}`,
      invite,
    })),
  ]
  const counts = intakes.data?.counts

  return (
    <div className="grid gap-4">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div className="grid gap-1">
          <p className="font-medium tabular-nums">
            {team.members.length} of {team.event.max_team_size} people · {builders}{' '}
            {builders === 1 ? 'builder' : 'builders'}
          </p>
          {counts && intakes.data && (
            <p className="text-sm text-muted-foreground tabular-nums">
              {counts.complete} of {intakes.data.members.length} intakes done
              {counts.device_flags > 0 &&
                ` · ${String(counts.device_flags)} ${counts.device_flags === 1 ? 'laptop needs' : 'laptops need'} a plan`}
            </p>
          )}
        </div>
        {manage &&
          (!team.permissions.changes_open ? (
            <p className="text-sm text-muted-foreground">
              The event has started, so you can't invite anyone new.
            </p>
          ) : team.status === 'rejected' ? (
            <p className="max-w-xs text-sm text-muted-foreground">
              Your team wasn't approved, so you can't invite anyone new. The reason is under
              Approval, below.
            </p>
          ) : (
            <InviteDialog team={team} invites={invites.data} />
          ))}
      </div>

      <ReplacedLink team={team} />
      {invites.isError && (
        <p role="alert" className="text-sm font-medium text-destructive-subtle-foreground">
          We couldn't load your invites. {errorMessage(invites.error)}
        </p>
      )}
      {problem && (
        <p role="alert" className="text-sm font-medium text-destructive-subtle-foreground">
          {problem}
        </p>
      )}

      <MembersTable
        team={team}
        rows={rows}
        showIntake={Boolean(intakes.data)}
        showGitHub={githubOf.size > 0 || Boolean(intakes.data)}
        onProblem={setProblem}
        onPending={setPending}
        onAnswers={setAnswers}
      />

      <p className="max-w-prose text-sm text-muted-foreground">
        Builders use Creator on their own laptop. Participants use the team page, Miro and design
        inspiration. Everyone can change their own choice until the event starts; the team leader
        can change anyone's.
      </p>
      {intakes.data && <PrivacyNote data={intakes.data} />}

      <Confirm
        team={team}
        pending={pending}
        onClose={() => {
          setPending(null)
        }}
      />
      <AnswersSheet
        member={answers}
        onClose={() => {
          setAnswers(null)
        }}
      />
    </div>
  )
}

function MembersTable({
  team,
  rows,
  showIntake,
  showGitHub,
  onProblem,
  onPending,
  onAnswers,
}: {
  team: Team
  rows: Row[]
  showIntake: boolean
  showGitHub: boolean
  onProblem: (message: string | null) => void
  onPending: (pending: Pending) => void
  onAnswers: (intake: MemberIntake) => void
}) {
  const { client, stored } = useTeamUpdate(team.id)
  const [saving, setSaving] = useState<string | null>(null)
  const now = useNow()
  const leaderCanChange = team.permissions.manage && team.permissions.changes_open
  // Handing over leadership works until the event ENDS, as the API allows (#9).
  const leaderCanHandOver =
    team.permissions.manage &&
    team.status !== 'withdrawn' &&
    now < new Date(team.event.ends_at).getTime()
  const tz = team.event.timezone

  const toggle = async (member: Member, next: boolean) => {
    setSaving(member.user_id)
    onProblem(null)
    try {
      stored(await setBuilder(client, team.id, member.user_id, next))
      refreshMemberData(client, team.id)
    } catch (error) {
      onProblem(errorMessage(error))
    } finally {
      setSaving(null)
    }
  }

  const resend = async (member: Member) => {
    onProblem(null)
    try {
      client.setQueryData(
        repositoryQueryKey(team.id),
        await resendInvite(client, team.id, member.user_id),
      )
      toast.success(`A new GitHub invitation is on its way to ${member.display_name}.`)
    } catch (error) {
      onProblem(repoErrorMessage(error))
    }
  }

  const cancel = async (invite: Invite) => {
    onProblem(null)
    try {
      client.setQueryData(invitesQueryKey(team.id), await cancelInvite(client, team.id, invite.id))
      toast.success(`Invite to ${invite.email} cancelled`)
    } catch (error) {
      onProblem(errorMessage(error))
    }
  }

  const columns: DataTableColumn<Row>[] = [
    {
      id: 'name',
      header: 'Name',
      rowHeader: true,
      sortValue: rowName,
      cell: (row) =>
        row.kind === 'member' ? (
          <span className="flex max-w-64 min-w-0 items-center gap-3">
            <Avatar name={row.member.display_name} src={row.member.avatar_url} size="sm" />
            <span className="min-w-0 truncate font-medium">
              {row.member.display_name}
              {row.member.user_id === team.my_user_id && (
                <span className="font-normal text-muted-foreground"> (you)</span>
              )}
            </span>
          </span>
        ) : (
          <span className="flex max-w-64 min-w-0 items-center gap-3">
            <span
              aria-hidden="true"
              className="flex size-8 shrink-0 items-center justify-center rounded-full border border-dashed text-muted-foreground"
            >
              <MailIcon className="size-4" />
            </span>
            <span className="min-w-0 truncate" title={row.invite.email}>
              {row.invite.email}
            </span>
            <Badge variant="neutral">Pending</Badge>
          </span>
        ),
    },
    {
      id: 'role',
      header: 'Role',
      sortValue: (row) => (row.kind === 'member' ? (row.member.role === 'leader' ? 0 : 1) : 2),
      cell: (row) =>
        row.kind === 'member' ? (
          row.member.role === 'leader' ? (
            <Badge variant="outline">
              <CrownIcon aria-hidden="true" />
              Team leader
            </Badge>
          ) : (
            <span className="text-muted-foreground">Member</span>
          )
        ) : (
          <span className="grid text-muted-foreground">
            <span>Invited</span>
            <span className="text-xs whitespace-nowrap">
              until {shortDay(row.invite.expires_at, tz)}
            </span>
          </span>
        ),
    },
    {
      id: 'builder',
      header: 'Builds',
      cell: (row) => {
        if (row.kind !== 'member') return null
        const { member } = row
        const isMe = member.user_id === team.my_user_id
        const canFlag = isMe ? team.permissions.edit_own_flag : leaderCanChange
        const label = member.is_builder ? 'Builder' : 'Participant'
        if (!canFlag) {
          return <Badge variant={member.is_builder ? 'info' : 'neutral'}>{label}</Badge>
        }
        return (
          <span className="inline-flex items-center gap-2">
            <Checkbox
              checked={member.is_builder}
              disabled={saving === member.user_id}
              aria-label={
                isMe ? "I'll build with Creator" : `${member.display_name} will build with Creator`
              }
              onCheckedChange={(v) => void toggle(member, v === true)}
            />
            <span aria-hidden="true">{label}</span>
          </span>
        )
      },
    },
  ]
  if (showIntake) {
    columns.push({
      id: 'intake',
      header: 'Intake',
      sortValue: (row) => (row.kind === 'member' ? row.intake?.status : undefined),
      cell: (row) => {
        if (row.kind !== 'member' || !row.intake) return null
        const { intake } = row
        const device = intake.answers.device
        return (
          <span className="inline-flex flex-wrap items-center justify-end gap-1.5 sm:justify-start">
            <Badge variant={STATUS_VARIANTS[intake.status]}>{STATUS_LABELS[intake.status]}</Badge>
            {isFlagged(device) && (
              <Badge variant="warning">
                {device.support === 'unsupported' ? 'Laptop not supported' : 'Check laptop'}
              </Badge>
            )}
          </span>
        )
      },
    })
  }
  if (showGitHub) {
    columns.push({
      id: 'github',
      header: 'GitHub',
      cell: (row) => {
        if (row.kind !== 'member') return null
        const login =
          row.github?.accepted_login ??
          row.github?.github_login ??
          row.intake?.answers.github?.username
        const status = row.github ? INVITE_STATUS[row.github.status] : undefined
        const unverified =
          !row.github && row.intake?.attention.includes('github_username') ? true : false
        const quiet =
          row.github?.status === 'no_username' || row.github?.status === 'username_unconfirmed'
        if (!login && (!status || quiet)) {
          return (
            <span className="whitespace-nowrap text-muted-foreground">
              {row.github?.status === 'username_unconfirmed' ? 'Not confirmed' : 'Not added yet'}
            </span>
          )
        }
        return (
          <span className="inline-flex flex-wrap items-center justify-end gap-1.5 sm:justify-start">
            {login && <span className="font-mono text-[0.8125rem]">@{login}</span>}
            {status && row.github?.status !== 'accepted' && (
              <Badge variant={status.variant}>{status.label}</Badge>
            )}
            {row.github?.status === 'accepted' && (
              <span className="inline-flex items-center text-success-subtle-foreground">
                <CheckIcon aria-hidden="true" className="size-4" />
                <span className="sr-only">Joined</span>
              </span>
            )}
            {unverified && <Badge variant="info">GitHub not verified</Badge>}
          </span>
        )
      },
    })
  }

  const rowActions = (row: Row): DataTableRowAction<Row>[] => {
    if (row.kind === 'invite') {
      return team.permissions.manage && team.permissions.changes_open
        ? [
            {
              label: 'Cancel invite',
              icon: <XIcon aria-hidden="true" />,
              destructive: true,
              onSelect: () => void cancel(row.invite),
            },
          ]
        : []
    }
    const { member } = row
    const isMe = member.user_id === team.my_user_id
    const actions: DataTableRowAction<Row>[] = []
    const intake = row.intake
    if (intake) {
      actions.push({
        label: 'See intake answers',
        icon: <EyeIcon aria-hidden="true" />,
        onSelect: () => {
          onAnswers(intake)
        },
      })
    }
    if (row.github?.can_resend) {
      actions.push({
        label: 'Resend GitHub invitation',
        icon: <SendIcon aria-hidden="true" />,
        onSelect: () => void resend(member),
      })
    }
    if (leaderCanHandOver && !isMe) {
      actions.push({
        label: 'Make leader',
        icon: <CrownIcon aria-hidden="true" />,
        onSelect: () => {
          onPending({ kind: 'leader', member })
        },
      })
    }
    if (leaderCanChange && !isMe && member.role !== 'leader') {
      actions.push({
        label: 'Remove from team',
        icon: <UserMinusIcon aria-hidden="true" />,
        destructive: true,
        onSelect: () => {
          onPending({ kind: 'remove', member })
        },
      })
    }
    if (isMe && team.permissions.leave) {
      actions.push({
        label: 'Leave team',
        icon: <LogOutIcon aria-hidden="true" />,
        destructive: true,
        onSelect: () => {
          onPending({ kind: 'leave', member })
        },
      })
    }
    return actions
  }

  return (
    <DataTable
      data={rows}
      columns={columns}
      getRowId={(row) => row.id}
      getRowLabel={rowName}
      label="Team members"
      rowActions={rowActions}
      empty={
        <EmptyState
          icon={<UsersIcon />}
          title="Nobody is on this team"
          description="Invite the people you'll build with."
        />
      }
    />
  )
}

/** After removing someone, the replacement join link, shown once (the old one stopped). */
function ReplacedLink({ team }: { team: Team }) {
  const fresh = useFreshJoinLink(team.id).data
  if (fresh?.reason !== 'member_removed' || !fresh.link.url) return null
  return (
    <Alert variant="info" icon>
      <div className="col-start-2 grid gap-3">
        <p data-testid="join-link-replaced" role="status">
          Your old join link stopped working when you removed someone, so they can't use it to come
          back. Here's a new one to share with anyone still to join.
        </p>
        <JoinLinkField
          url={fresh.link.url}
          expiresAt={fresh.link.expires_at}
          timeZone={team.event.timezone}
        />
      </div>
    </Alert>
  )
}

function PrivacyNote({ data }: { data: { needs_visible: boolean; team_open: boolean } }) {
  return (
    <p className="flex max-w-prose items-start gap-2 text-sm text-muted-foreground">
      <LockIcon className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
      {data.team_open
        ? 'Support needs are private: only the member, the team leader and the event managers can see them.'
        : data.needs_visible
          ? 'Support needs are private. This team is no longer taking part, so only the member and the event managers can see them.'
          : 'Support needs are private. Your team is no longer taking part, so only the event managers can see them.'}
    </p>
  )
}

/** Put focus back on the row's "…" menu button after its dialog closes. */
function focusRowMenu(name: string) {
  const trigger = document.querySelector<HTMLElement>(
    `[aria-label="${CSS.escape(`Actions for ${name}`)}"]`,
  )
  trigger?.focus()
}

const CONFIRM = {
  leader: (m: Member) => ({
    title: `Make ${m.display_name} the team leader?`,
    description:
      "They'll invite people, manage the team and can withdraw it. You stay on the team as a member.",
    confirmLabel: 'Make leader',
    pendingLabel: 'Handing over…',
    destructive: false,
  }),
  remove: (m: Member) => ({
    title: `Remove ${m.display_name} from the team?`,
    description:
      "They'll lose access to the team page. If your team has a join link, we'll replace it so they can't use it to come back. You can invite them again later.",
    confirmLabel: 'Remove',
    pendingLabel: 'Removing…',
    destructive: true,
  }),
  leave: () => ({
    title: 'Leave this team?',
    description:
      "You'll lose access to the team page. To come back, ask the team leader to invite you again.",
    confirmLabel: 'Leave team',
    pendingLabel: 'Leaving…',
    destructive: true,
  }),
} as const

/**
 * The confirmation for a row's action (make leader, remove, leave). Stays open with the reason
 * if it fails; focus goes back to the row's menu button when it closes.
 */
function Confirm({
  team,
  pending,
  onClose,
}: {
  team: Team
  pending: Pending
  onClose: () => void
}) {
  const { client, stored, refresh } = useTeamUpdate(team.id)
  const navigate = useNavigate()
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  // Keep the last one while the dialog animates closed, so focus can go back to its row.
  const [last, setLast] = useState<Pending>(pending)
  if (pending && pending !== last) setLast(pending)
  const shown = pending ?? last
  const words = shown ? CONFIRM[shown.kind](shown.member) : null
  const name = shown?.member.display_name ?? ''

  const run = async () => {
    if (!pending) return
    const { member } = pending
    setBusy(true)
    setProblem(null)
    try {
      if (pending.kind === 'leader') {
        stored(await makeLeader(client, team.id, member.user_id))
        refreshMemberData(client, team.id)
        toast.success(`${member.display_name} leads the team now`)
      } else if (pending.kind === 'remove') {
        const removed = await removeMember(client, team.id, member.user_id)
        if (removed.join_link) {
          client.setQueryData<FreshJoinLink>(freshJoinLinkQueryKey(team.id), {
            link: removed.join_link,
            reason: 'member_removed',
          })
        }
        void client.invalidateQueries({ queryKey: invitesQueryKey(team.id) })
        refreshMemberData(client, team.id)
        refresh()
        toast.success(`${member.display_name} was removed from the team`)
      } else {
        await removeMember(client, team.id, member.user_id)
        toast.success(`You left ${team.name}`, {
          description: 'To come back, ask the team leader to invite you again.',
        })
        // Not refetched: you can't see the team any more.
        void client.invalidateQueries({ queryKey: MY_TEAMS_QUERY_KEY })
        void client.invalidateQueries({ queryKey: OPEN_EVENTS_QUERY_KEY })
        void navigate('/teams')
      }
      onClose()
    } catch (error) {
      setProblem(errorMessage(error))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog
      open={pending !== null}
      onOpenChange={(open) => {
        if (!open) {
          setProblem(null)
          onClose()
        }
      }}
    >
      {words && (
        <DialogContent
          onCloseAutoFocus={(event) => {
            // The menu that opened this is gone: go back to its button, not to the page top.
            event.preventDefault()
            focusRowMenu(name)
          }}
        >
          <DialogHeader>
            <DialogTitle>{words.title}</DialogTitle>
            <DialogDescription>{words.description}</DialogDescription>
          </DialogHeader>
          {problem && (
            <p role="alert" className="text-sm font-medium text-destructive-subtle-foreground">
              {problem}
            </p>
          )}
          <DialogFooter>
            <DialogClose asChild>
              <Button variant="outline">Cancel</Button>
            </DialogClose>
            <Button
              variant={words.destructive ? 'destructive' : 'default'}
              busy={busy}
              onClick={() => void run()}
            >
              {busy ? words.pendingLabel : words.confirmLabel}
            </Button>
          </DialogFooter>
        </DialogContent>
      )}
    </Dialog>
  )
}

/** A member's intake answers, for the leader and event managers, in a side drawer. */
function AnswersSheet({ member, onClose }: { member: MemberIntake | null; onClose: () => void }) {
  const wide = useMediaQuery('(min-width: 40rem)')
  const [last, setLast] = useState<MemberIntake | null>(member)
  if (member && member !== last) setLast(member)
  const shown = member ?? last
  return (
    <Sheet
      open={member !== null}
      onOpenChange={(open) => {
        if (!open) onClose()
      }}
    >
      {shown && (
        <SheetContent
          side={wide ? 'right' : 'bottom'}
          onCloseAutoFocus={(event) => {
            event.preventDefault()
            focusRowMenu(shown.display_name)
          }}
        >
          <SheetHeader>
            <SheetTitle>{shown.display_name}</SheetTitle>
            <SheetDescription>
              Intake: {STATUS_LABELS[shown.status]}
              {shown.is_builder ? ' · Builder' : ''}
            </SheetDescription>
          </SheetHeader>
          <SheetBody>
            <dl className="grid gap-4 text-sm">
              <Answer label="Experience" value={skillLabel(shown.answers.skill_level)} />
              <Answer
                label="Would like to work on"
                value={roleLabels(shown.answers.roles).join(', ')}
              />
              <Answer label="Laptop" value={shown.answers.device?.label} />
              <Answer
                label="GitHub username"
                value={
                  shown.answers.github
                    ? shown.answers.github.verified
                      ? shown.answers.github.username
                      : `${shown.answers.github.username} (not verified yet)`
                    : shown.is_builder
                      ? null
                      : 'Skipped'
                }
              />
              <Answer
                label={
                  <span className="inline-flex items-center gap-1.5">
                    <LockIcon aria-hidden="true" className="size-3.5" />
                    Support needs (private)
                  </span>
                }
                value={
                  shown.answers.needs_hidden
                    ? 'Only the event managers can see this now'
                    : shown.answers.needs
                }
              />
            </dl>
          </SheetBody>
        </SheetContent>
      )}
    </Sheet>
  )
}

function Answer({ label, value }: { label: ReactNode; value: string | null | undefined }) {
  return (
    <div className="grid gap-1">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="break-words whitespace-pre-line">{value || 'Not answered yet'}</dd>
    </div>
  )
}

export const section: TeamPageSection = {
  id: 'members',
  title: 'Your team',
  linkLabel: 'Go to your team',
  order: 10,
  tab: 'team',
  Component: Members,
}
