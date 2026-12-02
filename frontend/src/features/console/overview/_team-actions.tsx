import type { Part } from '../panels/_team-environments-api'
import { ActionButton } from './_action-dialog'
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
  type TeamActionProps,
} from './_team-action-defs'

/** The team actions as buttons: each opens its confirmation (`_team-action-defs.ts`). */
export function ApproveAction(args: TeamActionProps) {
  return <ActionButton action={approveAction(useActionContext(), args)} />
}

export function RejectAction(args: TeamActionProps) {
  return <ActionButton action={rejectAction(useActionContext(), args)} />
}

export function ProvisionAction(args: TeamActionProps) {
  return <ActionButton action={provisionAction(useActionContext(), args)} />
}

export function RetrySetupAction(args: TeamActionProps) {
  return <ActionButton action={retrySetupAction(useActionContext(), args)} />
}

export function ReprovisionAction(args: TeamActionProps & { parts: Part[] }) {
  return <ActionButton action={reprovisionAction(useActionContext(), args)} />
}

export function CreateRepoAction(args: TeamActionProps) {
  return <ActionButton action={createRepoAction(useActionContext(), args)} />
}

export function ResendInviteAction(
  args: TeamActionProps & { member: { user_id: string; display_name: string } },
) {
  return <ActionButton action={resendInviteAction(useActionContext(), args)} />
}

export function SuspendAction(
  args: TeamActionProps & { member?: { user_id: string; display_name: string } },
) {
  return <ActionButton action={suspendAction(useActionContext(), args)} />
}

export function RestoreAction(
  args: TeamActionProps & { member?: { user_id: string; display_name: string } },
) {
  return <ActionButton action={restoreAction(useActionContext(), args)} />
}

export function QuotaAction(args: TeamActionProps & { available: boolean }) {
  return <ActionButton action={quotaAction(useActionContext(), args)} />
}
