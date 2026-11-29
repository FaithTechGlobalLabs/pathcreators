import { useQueryClient, type QueryClient } from '@tanstack/react-query'

import { FormField } from '../../../components/ui/form-field'
import { Input } from '../../../components/ui/input'
import { inputClasses } from '../../../components/ui/styles'
import {
  decideTeam,
  eventAccessQueryKey,
  restoreAccess,
  suspendAccess,
  type EventAccess,
} from '../../events/api'
import {
  repositoryQueryKey,
  resendInvite,
  useTeamRepository,
  type TeamRepository,
} from '../../team-repo/api'
import {
  reprovisionPart,
  retryFailed,
  startProvisioning,
  type Part,
} from '../panels/_team-environments-api'
import { ActionDialog, type FieldsProps, type Values } from './_action-dialog'
import { useRunAction } from './_action-status'
import {
  createRepositoryForTeam,
  patchTeam,
  refreshKeys,
  setTeamQuota,
  teamQuotaQueryKey,
  useTeamQuota,
  without,
  formOf,
  QUOTA_FIELDS,
  quotaChanges,
  type QuotaForm,
  belowUsage,
  type TeamQuota,
  type TeamQuotaChange,
} from './_actions-api'
import { teamOverviewQueryKey, type TeamOverview } from './_team-overview-api'

/** The API's limits: approval reasons (domain/teams/approval.py), suspensions, quota reasons. */
export const REASON_MAX = 500
export const REJECT_REASON_MIN = 10

export interface TeamRef {
  id: string
  name: string
}

interface TeamActionProps {
  eventId: string
  team: TeamRef
}

function useTeamRunner({ eventId, team }: TeamActionProps) {
  const run = useRunAction()
  return (spec: {
    pending: string
    done: string | ((answer: unknown) => string)
    call: () => Promise<unknown>
    patch?: (t: TeamOverview) => TeamOverview
    optimistic?: (client: QueryClient) => (() => void) | undefined
  }) =>
    run({
      key: team.id,
      pending: spec.pending,
      done: spec.done,
      // Stop answers in flight that would overwrite the optimistic change.
      cancel: [
        teamOverviewQueryKey(eventId),
        eventAccessQueryKey(eventId),
        teamQuotaQueryKey(team.id),
      ],
      optimistic: (client) => {
        const undoRow = spec.patch ? patchTeam(client, eventId, team.id, spec.patch) : undefined
        const undoMore = spec.optimistic?.(client)
        return () => {
          undoMore?.()
          undoRow?.()
        }
      },
      call: spec.call,
      refresh: refreshKeys(eventId, team.id),
    })
}

function text(value: unknown): string {
  return typeof value === 'string' ? value : ''
}

function attentionAfter(t: TeamOverview, ...drop: TeamOverview['attention']): TeamOverview {
  const attention = without(t.attention, ...drop)
  return { ...t, attention, needs_attention: attention.length > 0 }
}

// --- approval (E05.S4) -----------------------------------------------------------------------

export function ApproveAction(props: TeamActionProps) {
  const client = useQueryClient()
  const runner = useTeamRunner(props)
  const { team } = props
  return (
    <ActionDialog
      label="Approve"
      accessibleLabel={`Approve ${team.name}`}
      variant="default"
      title={`Approve ${team.name}?`}
      description="Its builders get access to Claude Code and the team gets its own space. We email the team leader."
      reason={{
        label: 'Note for the team leader',
        help: 'Optional. It goes in the approval email.',
        max: REASON_MAX,
      }}
      confirmLabel="Approve team"
      pendingLabel="Approving…"
      onConfirm={(reason) =>
        runner({
          pending: `Approving ${team.name}…`,
          done: `${team.name} is approved. Its space is being set up.`,
          patch: (t) => ({
            ...attentionAfter(t, 'awaiting_approval'),
            team_status: 'approved',
            stage: 'setting_up',
          }),
          call: () => decideTeam(client, team.id, 'approve', reason),
        })
      }
    />
  )
}

export function RejectAction(props: TeamActionProps) {
  const client = useQueryClient()
  const runner = useTeamRunner(props)
  const { team } = props
  return (
    <ActionDialog
      label="Reject"
      accessibleLabel={`Reject ${team.name}`}
      title={`Reject ${team.name}?`}
      description="The team stays registered but gets no access. We email the team leader your reason, so they know what to fix. You can approve it later."
      reason={{
        label: 'Reason',
        help: 'Say what is wrong and what would fix it, in a sentence or two.',
        required: true,
        min: REJECT_REASON_MIN,
        max: REASON_MAX,
      }}
      confirmLabel="Reject team"
      pendingLabel="Rejecting…"
      destructive
      onConfirm={(reason) =>
        runner({
          pending: `Rejecting ${team.name}…`,
          done: `${team.name} is rejected. The leader has your reason.`,
          patch: (t) => ({
            ...attentionAfter(t, 'awaiting_approval'),
            team_status: 'rejected',
            stage: 'rejected',
          }),
          call: () => decideTeam(client, team.id, 'reject', reason),
        })
      }
    />
  )
}

// --- provisioning (E07.S1) -------------------------------------------------------------------

export function ProvisionAction(props: TeamActionProps) {
  const client = useQueryClient()
  const runner = useTeamRunner(props)
  const { team } = props
  return (
    <ActionDialog
      label="Start setup"
      accessibleLabel={`Start setup for ${team.name}`}
      title={`Set up ${team.name}'s space now?`}
      description="We create the team's hosting space and database. It takes a few minutes; this console shows each part as it finishes."
      confirmLabel="Start setup"
      pendingLabel="Starting…"
      onConfirm={() =>
        runner({
          pending: `Starting setup for ${team.name}…`,
          done: `Setup for ${team.name} has started.`,
          patch: (t) => ({ ...t, stage: 'setting_up' }),
          call: () => startProvisioning(client, team.id),
        })
      }
    />
  )
}

export function RetrySetupAction(props: TeamActionProps) {
  const client = useQueryClient()
  const runner = useTeamRunner(props)
  const { team } = props
  return (
    <ActionDialog
      label="Retry setup"
      accessibleLabel={`Retry setup for ${team.name}`}
      title={`Try ${team.name}'s setup again?`}
      description="Every part that failed is queued again with fresh attempts. Parts that worked are left alone."
      confirmLabel="Retry setup"
      pendingLabel="Retrying…"
      onConfirm={() =>
        runner({
          pending: `Retrying setup for ${team.name}…`,
          done: `Setup for ${team.name} is being tried again.`,
          patch: (t) => ({ ...attentionAfter(t, 'provisioning_failed'), stage: 'setting_up' }),
          call: () => retryFailed(client, team.id),
        })
      }
    />
  )
}

function PartField({ values, set }: FieldsProps) {
  const parts = values.parts as Part[]
  return (
    <FormField label="Part">
      <select
        className={`${inputClasses} h-10`}
        value={text(values.part)}
        onChange={(e) => {
          set({ part: e.target.value })
        }}
      >
        {parts.map((p) => (
          <option key={p.part} value={p.part}>
            {p.title}
          </option>
        ))}
      </select>
    </FormField>
  )
}

export function ReprovisionAction({ parts, ...props }: TeamActionProps & { parts: Part[] }) {
  const client = useQueryClient()
  const runner = useTeamRunner(props)
  const { team } = props
  return (
    <ActionDialog
      label="Re-run a part"
      accessibleLabel={`Re-run a setup part for ${team.name}`}
      disabled={parts.length === 0}
      title={`Re-run part of ${team.name}'s setup?`}
      description="The part you pick runs again from the start, even if it worked. Use it when something was changed by hand."
      initial={() => ({ parts, part: parts[0]?.part ?? '' })}
      Fields={PartField}
      confirmLabel="Re-run part"
      pendingLabel="Queuing…"
      onConfirm={(_reason, values) => {
        const part = text(values.part)
        const title = parts.find((p) => p.part === part)?.title ?? part
        return runner({
          pending: `Re-running ${title} for ${team.name}…`,
          done: `${title} for ${team.name} is running again.`,
          patch: (t) => ({ ...t, stage: 'setting_up' }),
          call: () => reprovisionPart(client, team.id, part),
        })
      }}
    />
  )
}

// --- the repository, on the team's behalf (E07.S2) -------------------------------------------

function RepoNameField({ errors, values, set }: FieldsProps) {
  const repo = useTeamRepository(text(values.teamId))
  const shown = typeof values.name === 'string' ? values.name : (repo.data?.suggested_name ?? '')
  return (
    <FormField
      label="Repository name"
      description="Lower-case letters, numbers and dashes. The team's suggestion is filled in."
      error={errors.name}
      required
    >
      <Input
        value={shown}
        autoComplete="off"
        onChange={(e) => {
          set({ name: e.target.value })
        }}
      />
    </FormField>
  )
}

export function CreateRepoAction(props: TeamActionProps) {
  const client = useQueryClient()
  const runner = useTeamRunner(props)
  const { team } = props
  // What the person typed, else the team's suggestion (loaded by the field).
  const nameOf = (values: Values) =>
    (typeof values.name === 'string'
      ? values.name
      : (client.getQueryData<TeamRepository>(repositoryQueryKey(team.id))?.suggested_name ?? '')
    ).trim()
  return (
    <ActionDialog
      label="Create repository"
      accessibleLabel={`Create repository for ${team.name}`}
      title={`Create ${team.name}'s repository for them?`}
      description="Usually the team leader does this from the team page. We create it on GitHub from the starter template and invite every member who gave a GitHub username. The audit log records that you did it on the team's behalf."
      initial={() => ({ teamId: team.id })}
      Fields={RepoNameField}
      validate={(values) =>
        nameOf(values) === '' ? { name: 'Give the repository a name.' } : undefined
      }
      confirmLabel="Create repository"
      pendingLabel="Creating…"
      onConfirm={(_reason, values) => {
        const name = nameOf(values)
        return runner({
          pending: `Asking GitHub for ${team.name}'s repository…`,
          done: `${team.name}'s repository is being created.`,
          patch: (t) => ({
            ...attentionAfter(t, 'no_repo'),
            repo: { ...t.repo, requested: true },
          }),
          call: () => createRepositoryForTeam(client, team.id, name),
        })
      }}
    />
  )
}

export function ResendInviteAction({
  member,
  ...props
}: TeamActionProps & { member: { user_id: string; display_name: string } }) {
  const client = useQueryClient()
  const runner = useTeamRunner(props)
  const { team } = props
  return (
    <ActionDialog
      label="Resend invite"
      accessibleLabel={`Resend invite to ${member.display_name}`}
      title={`Send ${member.display_name} a new GitHub invitation?`}
      description={`GitHub emails them a fresh invitation to ${team.name}'s repository. There is a daily limit per person.`}
      confirmLabel="Resend invite"
      pendingLabel="Sending…"
      onConfirm={() =>
        runner({
          pending: `Resending ${member.display_name}'s invitation…`,
          done: `${member.display_name} has a new GitHub invitation.`,
          call: () => resendInvite(client, team.id, member.user_id),
        })
      }
    />
  )
}

// --- AI access (E06.S4) ----------------------------------------------------------------------

const SUSPEND_HELP =
  'Optional. Only this event’s managers see it. It is never sent to the builder and never kept in the audit log.'

function patchAccess(
  client: QueryClient,
  eventId: string,
  teamId: string,
  userId: string | undefined,
  suspension: EventAccess['teams'][number]['suspension'],
): () => void {
  const key = eventAccessQueryKey(eventId)
  const before = client.getQueryData<EventAccess>(key)
  if (!before) return () => undefined
  client.setQueryData<EventAccess>(key, {
    ...before,
    teams: before.teams.map((t) => {
      if (t.team_id !== teamId) return t
      if (!userId) return { ...t, suspension }
      return {
        ...t,
        members: t.members.map((m) => (m.user_id === userId ? { ...m, suspension } : m)),
      }
    }),
  })
  return () => {
    client.setQueryData(key, before)
  }
}

function pausedNow(reason: string) {
  return {
    suspended_at: new Date().toISOString(),
    suspended_by_name: null,
    reason: reason || null,
  }
}

export function SuspendAction({
  member,
  ...props
}: TeamActionProps & { member?: { user_id: string; display_name: string } }) {
  const client = useQueryClient()
  const runner = useTeamRunner(props)
  const { eventId, team } = props
  const who = member ? member.display_name : team.name
  return (
    <ActionDialog
      label="Pause AI"
      accessibleLabel={`Pause AI access for ${who}`}
      title={`Pause AI access for ${who}?`}
      description={
        member
          ? `${member.display_name}'s Claude Code stops working within seconds, for the whole event. The rest of ${team.name} carries on. You can restore it at any time.`
          : `Claude Code stops working within seconds for everyone on ${team.name}. You can restore it at any time.`
      }
      reason={{ label: 'Reason', help: SUSPEND_HELP, max: REASON_MAX }}
      confirmLabel="Pause AI access"
      pendingLabel="Pausing…"
      destructive
      onConfirm={(reason) =>
        runner({
          pending: `Pausing AI access for ${who}…`,
          done: `AI access is paused for ${who}.`,
          optimistic: (c) => patchAccess(c, eventId, team.id, member?.user_id, pausedNow(reason)),
          call: () =>
            suspendAccess(client, { eventId, teamId: team.id, userId: member?.user_id }, reason),
        })
      }
    />
  )
}

export function RestoreAction({
  member,
  ...props
}: TeamActionProps & { member?: { user_id: string; display_name: string } }) {
  const client = useQueryClient()
  const runner = useTeamRunner(props)
  const { eventId, team } = props
  const who = member ? member.display_name : team.name
  return (
    <ActionDialog
      label="Restore AI"
      accessibleLabel={`Restore AI access for ${who}`}
      title={`Restore AI access for ${who}?`}
      description="Claude Code works again within seconds. The pause's reason is deleted."
      confirmLabel="Restore AI access"
      pendingLabel="Restoring…"
      onConfirm={() =>
        runner({
          pending: `Restoring AI access for ${who}…`,
          done: `AI access is back for ${who}.`,
          optimistic: (c) => patchAccess(c, eventId, team.id, member?.user_id, null),
          call: () => restoreAccess(client, { eventId, teamId: team.id, userId: member?.user_id }),
        })
      }
    />
  )
}

// --- AI quota (console API) ------------------------------------------------------------------

function QuotaFields({ errors, values, set }: FieldsProps) {
  const teamName = text(values.teamName)
  const quota = useTeamQuota(text(values.teamId))
  const current = quota.data
  if (!current) {
    return (
      <p role="status" className="text-sm text-muted-foreground">
        Loading the team’s quota…
      </p>
    )
  }
  if (!current.set_up) {
    return (
      <p className="text-sm">
        {teamName} has no AI quota yet. Teams get one when they are approved.
      </p>
    )
  }
  const edits = (values.edits ?? {}) as Partial<QuotaForm>
  const form: QuotaForm = { ...formOf(current), ...edits }
  const warnings = belowUsage(current, form)
  return (
    <>
      <p className="text-sm">
        Used so far: ${current.used_usd.toFixed(2)} of ${current.budget_usd.toFixed(2)},{' '}
        {current.used_tokens.toLocaleString('en-US')} tokens. The budget can be at most $
        {current.max_budget_usd.toFixed(2)}: the event’s spend cap of ${current.spend_cap_usd} per
        team minus its hosting, database and build costs.
      </p>
      <p className="text-sm font-medium">
        {current.source === 'manual'
          ? 'This quota was changed by hand, so it no longer follows the event’s defaults.'
          : 'Saving stops this quota following the event’s defaults: later changes to the event’s default budget and limits won’t reach this team.'}
      </p>
      <div className="grid gap-4 sm:grid-cols-2">
        {QUOTA_FIELDS.map(({ field, label, help, min }) => (
          <FormField key={field} label={label} description={help} error={errors[field]}>
            <Input
              type="number"
              inputMode={field === 'budget_usd' ? 'decimal' : 'numeric'}
              min={min}
              step={field === 'budget_usd' ? '0.01' : '1'}
              value={form[field]}
              onChange={(e) => {
                set({ edits: { ...edits, [field]: e.target.value } })
              }}
            />
          </FormField>
        ))}
      </div>
      <div aria-live="polite" className="text-sm font-medium text-destructive">
        {warnings.length > 0 && (
          <p>
            {warnings.join(' ')} If you save, {teamName}’s AI pauses until you raise it again.
          </p>
        )}
      </div>
    </>
  )
}

export function QuotaAction({ available, ...props }: TeamActionProps & { available: boolean }) {
  const client = useQueryClient()
  const runner = useTeamRunner(props)
  const { team } = props
  const current = () => client.getQueryData<TeamQuota>(teamQuotaQueryKey(team.id))
  const formFrom = (quota: TeamQuota, values: Values): QuotaForm => ({
    ...formOf(quota),
    ...((values.edits ?? {}) as Partial<QuotaForm>),
  })

  return (
    <ActionDialog
      label="Change AI quota"
      accessibleLabel={`Change AI quota for ${team.name}`}
      title={`Change ${team.name}'s AI quota`}
      description="Changes reach every builder within seconds. Usage so far is kept."
      initial={() => ({ teamId: team.id, teamName: team.name })}
      Fields={QuotaFields}
      validate={(values) => {
        const quota = current()
        if (!quota) return { form: 'The quota is still loading. Try again in a moment.' }
        if (!quota.set_up) return { form: `${team.name} has no AI quota yet.` }
        const { body, problems } = quotaChanges(quota, formFrom(quota, values))
        if (Object.keys(problems).length > 0) return problems
        if (Object.keys(body).length === 0) return { form: 'Change at least one value first.' }
        return undefined
      }}
      reason={{ label: 'Reason', help: 'Optional. It is kept in the audit log.', max: REASON_MAX }}
      confirmLabel="Save quota"
      pendingLabel="Saving…"
      disabled={!available}
      onConfirm={async (reason, values) => {
        const quota = current()
        if (!quota) return
        const { body } = quotaChanges(quota, formFrom(quota, values))
        await runner({
          pending: `Saving ${team.name}'s AI quota…`,
          done: (answer) => {
            const warnings = (answer as TeamQuotaChange | undefined)?.warnings ?? []
            return [`${team.name}'s AI quota is saved.`, ...warnings].join(' ')
          },
          optimistic: (c) => {
            const key = teamQuotaQueryKey(team.id)
            const before = c.getQueryData<TeamQuota>(key)
            if (before) {
              c.setQueryData<TeamQuota>(key, {
                ...before,
                ...Object.fromEntries(Object.entries(body).map(([k, v]) => [k, Number(v)])),
                source: 'manual',
              })
            }
            return () => {
              c.setQueryData(key, before)
            }
          },
          call: () => setTeamQuota(client, team.id, { ...body, reason: reason || null }),
        })
      }}
    />
  )
}
