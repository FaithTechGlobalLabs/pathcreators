import { useQueryClient, type QueryClient } from '@tanstack/react-query'
import { useContext } from 'react'

import {
  decideTeam,
  type TeamAccess,
  eventAccessQueryKey,
  restoreAccess,
  suspendAccess,
  type EventAccess,
} from '../../events/api'
import { repositoryQueryKey, resendInvite, type TeamRepository } from '../../team-repo/api'
import {
  reprovisionPart,
  retryFailed,
  startProvisioning,
  type Part,
} from '../panels/_team-environments-api'
import type { ActionDef, Values } from './_action-dialog'
import { ActionStatusContext, type ActionSpec } from './_action-status'
import {
  createRepositoryForTeam,
  formOf,
  patchTeam,
  quotaChanges,
  refreshKeys,
  setTeamQuota,
  teamQuotaQueryKey,
  without,
  type QuotaForm,
  type TeamQuota,
  type TeamQuotaChange,
} from './_actions-api'
import { PartField, QuotaFields, RepoNameField } from './_team-action-fields'
import { teamOverviewQueryKey, type TeamOverview } from './_team-overview-api'

/**
 * The console's team actions (E12.S2, OPS-02) as definitions: each says its button's words and
 * its confirmation. A button (`_team-actions.tsx`) or a menu item (`useOpenAction`) opens it in
 * the console's dialog host. The API decides who may act and audits every change.
 */
export const REASON_MAX = 500
export const REJECT_REASON_MIN = 10

export interface TeamRef {
  id: string
  name: string
  /** How many builders use AI on the team, for the impact of pausing it. */
  builders?: number
}

export interface TeamActionProps {
  eventId: string
  team: TeamRef
}

/**
 * What every action needs from React: the query client and the console's action runner. Read
 * once (`useActionContext`), so actions can be built for a whole table of rows, for buttons
 * (`ApproveAction`) and for menus (`approveAction(ctx, …)`) alike.
 */
export interface ActionContext {
  client: QueryClient
  run: (spec: ActionSpec) => Promise<void>
}

export function useActionContext(): ActionContext {
  const client = useQueryClient()
  const host = useContext(ActionStatusContext)
  return {
    client,
    run: (spec) => {
      if (!host) throw new Error('Console actions need an ActionStatusProvider')
      return host.run(spec)
    },
  }
}

function teamRunner({ run }: ActionContext, { eventId, team }: TeamActionProps) {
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

export function approveAction(ctx: ActionContext, props: TeamActionProps): ActionDef {
  const { client } = ctx
  const runner = teamRunner(ctx, props)
  const { team } = props
  return {
    label: 'Approve',
    accessibleLabel: `Approve ${team.name}`,
    variant: 'default',
    config: {
      title: `Approve ${team.name}?`,
      description:
        'Its builders get access to Claude and the team gets its own space. We email the team leader.',
      reason: {
        label: 'Note for the team leader',
        help: 'Optional. It goes in the approval email.',
        max: REASON_MAX,
      },
      confirmLabel: 'Approve team',
      pendingLabel: 'Approving…',
      onConfirm: (reason) =>
        runner({
          pending: `Approving ${team.name}…`,
          done: `${team.name} is approved. Its space is being set up.`,
          patch: (t) => ({
            ...attentionAfter(t, 'awaiting_approval'),
            team_status: 'approved',
            stage: 'setting_up',
          }),
          call: () => decideTeam(client, team.id, 'approve', reason),
        }),
    },
  }
}

export function rejectAction(ctx: ActionContext, props: TeamActionProps): ActionDef {
  const { client } = ctx
  const runner = teamRunner(ctx, props)
  const { team } = props
  return {
    label: 'Reject',
    accessibleLabel: `Reject ${team.name}`,
    config: {
      title: `Reject ${team.name}?`,
      description:
        'The team stays registered but gets no access. We email the team leader your reason, so they know what to fix. You can approve it later.',
      reason: {
        label: 'Reason',
        help: 'Say what is wrong and what would fix it, in a sentence or two.',
        required: true,
        min: REJECT_REASON_MIN,
        max: REASON_MAX,
      },
      impact: 'The team gets no repository, hosting or AI until you approve it.',
      confirmLabel: 'Reject team',
      pendingLabel: 'Rejecting…',
      destructive: true,
      onConfirm: (reason) =>
        runner({
          pending: `Rejecting ${team.name}…`,
          done: `${team.name} is rejected. The leader has your reason.`,
          patch: (t) => ({
            ...attentionAfter(t, 'awaiting_approval'),
            team_status: 'rejected',
            stage: 'rejected',
          }),
          call: () => decideTeam(client, team.id, 'reject', reason),
        }),
    },
  }
}

// --- provisioning (E07.S1) -------------------------------------------------------------------

export function provisionAction(ctx: ActionContext, props: TeamActionProps): ActionDef {
  const { client } = ctx
  const runner = teamRunner(ctx, props)
  const { team } = props
  return {
    label: 'Start setup',
    accessibleLabel: `Start setup for ${team.name}`,
    config: {
      title: `Set up ${team.name}'s space now?`,
      description:
        "We create the team's hosting space and database. It takes a few minutes; this console shows each part as it finishes.",
      confirmLabel: 'Start setup',
      pendingLabel: 'Starting…',
      onConfirm: () =>
        runner({
          pending: `Starting setup for ${team.name}…`,
          done: `Setup for ${team.name} has started.`,
          patch: (t) => ({ ...t, stage: 'setting_up' }),
          call: () => startProvisioning(client, team.id),
        }),
    },
  }
}

export function retrySetupAction(ctx: ActionContext, props: TeamActionProps): ActionDef {
  const { client } = ctx
  const runner = teamRunner(ctx, props)
  const { team } = props
  return {
    label: 'Retry setup',
    accessibleLabel: `Retry setup for ${team.name}`,
    config: {
      title: `Try ${team.name}'s setup again?`,
      description:
        'Every part that failed is queued again with fresh attempts. Parts that worked are left alone.',
      confirmLabel: 'Retry setup',
      pendingLabel: 'Retrying…',
      onConfirm: () =>
        runner({
          pending: `Retrying setup for ${team.name}…`,
          done: `Setup for ${team.name} is being tried again.`,
          patch: (t) => ({ ...attentionAfter(t, 'provisioning_failed'), stage: 'setting_up' }),
          call: () => retryFailed(client, team.id),
        }),
    },
  }
}

export function reprovisionAction(
  ctx: ActionContext,
  { parts, ...props }: TeamActionProps & { parts: Part[] },
): ActionDef {
  const { client } = ctx
  const runner = teamRunner(ctx, props)
  const { team } = props
  return {
    label: 'Re-run a part',
    accessibleLabel: `Re-run a setup part for ${team.name}`,
    disabled: parts.length === 0,
    config: {
      title: `Re-run part of ${team.name}'s setup?`,
      description:
        'The part you pick runs again from the start, even if it worked. Use it when something was changed by hand.',
      initial: () => ({ parts, part: parts[0]?.part ?? '' }),
      Fields: PartField,
      confirmLabel: 'Re-run part',
      pendingLabel: 'Queuing…',
      onConfirm: (_reason, values) => {
        const part = text(values.part)
        const title = parts.find((p) => p.part === part)?.title ?? part
        return runner({
          pending: `Re-running ${title} for ${team.name}…`,
          done: `${title} for ${team.name} is running again.`,
          patch: (t) => ({ ...t, stage: 'setting_up' }),
          call: () => reprovisionPart(client, team.id, part),
        })
      },
    },
  }
}

// --- the repository, on the team's behalf (E07.S2) -------------------------------------------

export function createRepoAction(ctx: ActionContext, props: TeamActionProps): ActionDef {
  const { client } = ctx
  const runner = teamRunner(ctx, props)
  const { team } = props
  // What the person typed, else the team's suggestion (loaded by the field).
  const nameOf = (values: Values) =>
    (typeof values.name === 'string'
      ? values.name
      : (client.getQueryData<TeamRepository>(repositoryQueryKey(team.id))?.suggested_name ?? '')
    ).trim()
  return {
    label: 'Create repository',
    accessibleLabel: `Create repository for ${team.name}`,
    config: {
      title: `Create ${team.name}'s repository for them?`,
      description:
        "Usually the team leader does this from the team page. We create it on GitHub from the starter template and invite every member who gave a GitHub username. The audit log records that you did it on the team's behalf.",
      initial: () => ({ teamId: team.id }),
      Fields: RepoNameField,
      validate: (values) =>
        nameOf(values) === '' ? { name: 'Give the repository a name.' } : undefined,
      confirmLabel: 'Create repository',
      pendingLabel: 'Creating…',
      onConfirm: (_reason, values) => {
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
      },
    },
  }
}

export function resendInviteAction(
  ctx: ActionContext,
  { member, ...props }: TeamActionProps & { member: { user_id: string; display_name: string } },
): ActionDef {
  const { client } = ctx
  const runner = teamRunner(ctx, props)
  const { team } = props
  return {
    label: 'Resend invite',
    accessibleLabel: `Resend invite to ${member.display_name}`,
    config: {
      title: `Send ${member.display_name} a new GitHub invitation?`,
      description: `GitHub emails them a fresh invitation to ${team.name}'s repository. There is a daily limit per person.`,
      confirmLabel: 'Resend invite',
      pendingLabel: 'Sending…',
      onConfirm: () =>
        runner({
          pending: `Resending ${member.display_name}'s invitation…`,
          done: `${member.display_name} has a new GitHub invitation.`,
          call: () => resendInvite(client, team.id, member.user_id),
        }),
    },
  }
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

export function suspendAction(
  ctx: ActionContext,
  { member, ...props }: TeamActionProps & { member?: { user_id: string; display_name: string } },
): ActionDef {
  const { client } = ctx
  const runner = teamRunner(ctx, props)
  const { eventId, team } = props
  const who = member ? member.display_name : team.name
  return {
    label: 'Pause AI',
    accessibleLabel: `Pause AI for ${who}`,
    config: {
      title: `Pause AI for ${who}?`,
      description: member
        ? `Claude stops answering in ${member.display_name}'s Creator within seconds, for the whole event. The rest of ${team.name} carries on. You can restore it at any time.`
        : `Claude stops answering in Creator within seconds for everyone on ${team.name}. You can restore it at any time.`,
      impact: member
        ? undefined
        : team.builders === undefined
          ? `Every builder on ${team.name} loses AI on their next prompt.`
          : team.builders === 1
            ? `1 builder on ${team.name} loses AI on their next prompt.`
            : `${String(team.builders)} builders on ${team.name} lose AI on their next prompt.`,
      // Pausing a whole team mid-event: type its name, so it is never a slip (C-09).
      confirmText: member ? undefined : team.name,
      reason: { label: 'Reason', help: SUSPEND_HELP, max: REASON_MAX },
      confirmLabel: 'Pause AI',
      pendingLabel: 'Pausing…',
      destructive: true,
      onConfirm: (reason) =>
        runner({
          pending: `Pausing AI for ${who}…`,
          done: `AI is paused for ${who}.`,
          optimistic: (c) => patchAccess(c, eventId, team.id, member?.user_id, pausedNow(reason)),
          call: () =>
            suspendAccess(client, { eventId, teamId: team.id, userId: member?.user_id }, reason),
        }),
    },
  }
}

export function restoreAction(
  ctx: ActionContext,
  { member, ...props }: TeamActionProps & { member?: { user_id: string; display_name: string } },
): ActionDef {
  const { client } = ctx
  const runner = teamRunner(ctx, props)
  const { eventId, team } = props
  const who = member ? member.display_name : team.name
  return {
    label: 'Restore AI',
    accessibleLabel: `Restore AI for ${who}`,
    config: {
      title: `Restore AI for ${who}?`,
      description: "Claude works again in Creator within seconds. The pause's reason is deleted.",
      confirmLabel: 'Restore AI',
      pendingLabel: 'Restoring…',
      onConfirm: () =>
        runner({
          pending: `Restoring AI for ${who}…`,
          done: `AI is back on for ${who}.`,
          optimistic: (c) => patchAccess(c, eventId, team.id, member?.user_id, null),
          call: () => restoreAccess(client, { eventId, teamId: team.id, userId: member?.user_id }),
        }),
    },
  }
}

// --- AI quota (console API) ------------------------------------------------------------------

export function quotaAction(
  ctx: ActionContext,
  { available, ...props }: TeamActionProps & { available: boolean },
): ActionDef {
  const { client } = ctx
  const runner = teamRunner(ctx, props)
  const { team } = props
  const current = () => client.getQueryData<TeamQuota>(teamQuotaQueryKey(team.id))
  const formFrom = (quota: TeamQuota, values: Values): QuotaForm => ({
    ...formOf(quota),
    ...((values.edits ?? {}) as Partial<QuotaForm>),
  })

  return {
    label: 'Change AI quota',
    accessibleLabel: `Change AI quota for ${team.name}`,
    disabled: !available,
    config: {
      title: `Change ${team.name}'s AI quota`,
      description: 'Changes reach every builder within seconds. Usage so far is kept.',
      initial: () => ({ teamId: team.id, teamName: team.name }),
      Fields: QuotaFields,
      validate: (values) => {
        const quota = current()
        if (!quota) return { form: 'The quota is still loading. Try again in a moment.' }
        if (!quota.set_up) return { form: `${team.name} has no AI quota yet.` }
        const { body, problems } = quotaChanges(quota, formFrom(quota, values))
        if (Object.keys(problems).length > 0) return problems
        if (Object.keys(body).length === 0) return { form: 'Change at least one value first.' }
        return undefined
      },
      reason: { label: 'Reason', help: 'Optional. It is kept in the audit log.', max: REASON_MAX },
      confirmLabel: 'Save quota',
      pendingLabel: 'Saving…',
      onConfirm: async (reason, values) => {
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
      },
    },
  }
}

/** The actions that fit a team now, for its "⋯" menu: decide, repair, pause, change quota. */
export function rowActionDefs(
  ctx: ActionContext,
  eventId: string,
  team: TeamOverview,
  access: TeamAccess | undefined,
) {
  const ref: TeamRef = {
    id: team.team_id,
    name: team.team_name,
    builders: team.members.builders,
  }
  const props = { eventId, team: ref }
  const approved = team.team_status === 'approved'
  const list: { def: ActionDef; destructive: boolean }[] = []
  if (team.team_status === 'pending') {
    list.push({ def: approveAction(ctx, props), destructive: false })
  }
  if (team.stage === 'failed') list.push({ def: retrySetupAction(ctx, props), destructive: false })
  if (team.stage === 'awaiting_repo' && !team.repo.requested) {
    list.push({ def: createRepoAction(ctx, props), destructive: false })
  }
  if (approved) {
    list.push({
      def: quotaAction(ctx, { ...props, available: team.ai.status !== 'not_set_up' }),
      destructive: false,
    })
    if (access?.suspension) list.push({ def: restoreAction(ctx, props), destructive: false })
    else list.push({ def: suspendAction(ctx, props), destructive: true })
  }
  if (team.team_status === 'pending') {
    list.push({ def: rejectAction(ctx, props), destructive: true })
  }
  return list
}
