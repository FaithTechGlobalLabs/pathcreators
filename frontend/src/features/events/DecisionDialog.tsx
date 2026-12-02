import { useQueryClient } from '@tanstack/react-query'
import { CheckIcon, XIcon } from 'lucide-react'
import { useState, type SyntheticEvent } from 'react'

import { ApiError } from '../../app/auth/session'
import { Button } from '../../components/ui/button'
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '../../components/ui/dialog'
import { FormField } from '../../components/ui/form-field'
import { Textarea } from '../../components/ui/textarea'
import { decideTeam, errorMessage, type Decision, type EventTeam } from './api'

/** The API's limits (backend `domain/teams/approval.py`). */
export const REASON_MAX = 500
export const REASON_MIN = 10

const REASON_FIELD_CODES = new Set(['reason_required', 'reason_too_long'])

const COPY = {
  approve: {
    trigger: 'Approve',
    title: (team: string) => `Approve ${team}?`,
    description:
      'Its builders get access to Claude and the team gets its own space. We email the team leader.',
    label: 'Note for the team leader',
    help: 'Optional. It goes in the approval email.',
    confirm: 'Approve team',
    pending: 'Approving…',
  },
  reject: {
    trigger: 'Reject',
    title: (team: string) => `Reject ${team}?`,
    description:
      'The team stays registered but gets no access. We email the team leader your reason, so they know what to fix. You can approve it later.',
    label: 'Reason',
    help: 'Say what is wrong and what would fix it, in a sentence or two.',
    confirm: 'Reject team',
    pending: 'Rejecting…',
  },
} as const

/**
 * Approve or reject one team, with a reason (required to reject). The dialog stays open and
 * shows the problem if the API refuses.
 */
export function DecisionDialog({
  team,
  decision,
  onDecided,
  open: controlledOpen,
  onOpenChange,
  fullWidth = false,
}: {
  team: EventTeam
  decision: Decision
  onDecided: (team: EventTeam) => void
  /** Controlled: opened from elsewhere (a row's menu). Then there is no trigger button. */
  open?: boolean
  onOpenChange?: (open: boolean) => void
  /** The trigger fills its cell (phone cards). */
  fullWidth?: boolean
}) {
  const client = useQueryClient()
  const copy = COPY[decision]
  const [ownOpen, setOwnOpen] = useState(false)
  const controlled = controlledOpen !== undefined
  const open = controlled ? controlledOpen : ownOpen
  const setOpen = (next: boolean) => {
    if (!controlled) setOwnOpen(next)
    onOpenChange?.(next)
  }
  const [reason, setReason] = useState('')
  const [pending, setPending] = useState(false)
  const [fieldError, setFieldError] = useState<string | undefined>()
  const [problem, setProblem] = useState<string | null>(null)
  const required = decision === 'reject'

  const reset = () => {
    setReason('')
    setFieldError(undefined)
    setProblem(null)
  }

  /** What is wrong with the reason, if anything (checked again as they type, once shown). */
  const check = (value: string): string | undefined => {
    const text = value.trim()
    if (required && text.length < REASON_MIN)
      return 'Tell the team leader why, in a sentence, so they know what to fix.'
    if (text.length > REASON_MAX)
      return `Keep the reason to ${String(REASON_MAX)} characters or fewer.`
    return undefined
  }

  const submit = async (event: SyntheticEvent) => {
    event.preventDefault()
    const text = reason.trim()
    const wrong = check(reason)
    if (wrong) {
      setFieldError(wrong)
      return
    }
    setPending(true)
    setFieldError(undefined)
    setProblem(null)
    try {
      const decided = await decideTeam(client, team.id, decision, text)
      setOpen(false)
      reset()
      onDecided(decided)
    } catch (error) {
      if (error instanceof ApiError && REASON_FIELD_CODES.has(error.code)) {
        setFieldError(error.message)
      } else {
        setProblem(errorMessage(error))
      }
    } finally {
      setPending(false)
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        setOpen(next)
        if (!next) reset()
      }}
    >
      {!controlled && (
        <DialogTrigger asChild>
          <Button
            size="sm"
            variant={decision === 'reject' ? 'outline' : 'default'}
            aria-label={`${copy.trigger} ${team.name}`}
            className={fullWidth ? 'h-11 flex-1 sm:h-9 sm:flex-none' : undefined}
          >
            {decision === 'approve' ? (
              <CheckIcon aria-hidden="true" />
            ) : (
              <XIcon aria-hidden="true" />
            )}
            {copy.trigger}
          </Button>
        </DialogTrigger>
      )}
      <DialogContent>
        <form
          noValidate
          className="grid gap-4"
          onSubmit={(event) => {
            void submit(event)
          }}
        >
          <DialogHeader>
            <DialogTitle>{copy.title(team.name)}</DialogTitle>
            <DialogDescription>{copy.description}</DialogDescription>
          </DialogHeader>
          <FormField
            label={copy.label}
            description={copy.help}
            error={fieldError}
            required={required}
          >
            <Textarea
              value={reason}
              maxLength={REASON_MAX * 2}
              rows={4}
              onChange={(event) => {
                setReason(event.target.value)
                // Once fixed, the error goes (#34).
                if (fieldError) setFieldError(check(event.target.value))
              }}
            />
          </FormField>
          {problem && (
            <p role="alert" className="text-sm font-medium text-destructive">
              {problem}
            </p>
          )}
          <DialogFooter>
            <DialogClose asChild>
              <Button type="button" variant="outline">
                Cancel
              </Button>
            </DialogClose>
            <Button
              type="submit"
              variant={decision === 'reject' ? 'destructive' : 'default'}
              busy={pending}
            >
              {pending ? copy.pending : copy.confirm}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
