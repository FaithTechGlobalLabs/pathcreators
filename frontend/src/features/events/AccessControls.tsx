import { useQueryClient } from '@tanstack/react-query'
import { PauseIcon, PlayIcon } from 'lucide-react'
import { useState, type SyntheticEvent } from 'react'

import { Avatar } from '../../components/ui/avatar'
import { Badge } from '../../components/ui/badge'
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
import { Input } from '../../components/ui/input'
import { Textarea } from '../../components/ui/textarea'
import {
  errorMessage,
  eventAccessQueryKey,
  restoreAccess,
  suspendAccess,
  type AccessTarget,
  type EventAccess,
  type MemberAccess,
  type TeamAccess,
} from './api'
import { formatDateTime } from './format'

/** The API's limit (backend `gateway/access/models.py`). */
export const SUSPEND_REASON_MAX = 500

type Suspension = NonNullable<TeamAccess['suspension']>
type OffTeam = EventAccess['off_team'][number]

/** "Paused by Sam, Sun, 10 Mar 2030, 20:15: Shared their token" */
function pausedLine(s: Suspension, timeZone: string): string {
  const who = s.suspended_by_name ?? 'an event manager'
  const line = `Paused by ${who}, ${formatDateTime(s.suspended_at, timeZone)}`
  return s.reason ? `${line}. Reason: ${s.reason}` : line
}

/**
 * Pause (with an optional reason) or restore AI for a team or one builder (GW-08). Both
 * gateways follow within a minute; the builder's Creator says their AI is paused. Pausing a
 * whole team asks for its name to be typed, as in the console (#36).
 */
export function AccessDialog({
  target,
  name,
  suspended,
  isTeam,
  onChanged,
  open: controlledOpen,
  onOpenChange,
}: {
  target: AccessTarget
  /** The team's or the person's name. */
  name: string
  suspended: boolean
  isTeam: boolean
  onChanged: (words: string) => void
  /** Controlled: opened from elsewhere (a row's menu). Then there is no trigger button. */
  open?: boolean
  onOpenChange?: (open: boolean) => void
}) {
  const client = useQueryClient()
  const [ownOpen, setOwnOpen] = useState(false)
  const controlled = controlledOpen !== undefined
  const open = controlled ? controlledOpen : ownOpen
  const setOpen = (next: boolean) => {
    if (!controlled) setOwnOpen(next)
    onOpenChange?.(next)
  }
  const [reason, setReason] = useState('')
  const [pending, setPending] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const [reasonError, setReasonError] = useState<string | undefined>()
  const [typed, setTyped] = useState('')
  const who = isTeam ? `every builder on ${name}` : name
  const needsTyping = isTeam && !suspended
  const typedOk = !needsTyping || typed.trim() === name

  const submit = async (e: SyntheticEvent) => {
    e.preventDefault()
    if (!suspended && reason.trim().length > SUSPEND_REASON_MAX) {
      setReasonError(`Keep the reason to ${String(SUSPEND_REASON_MAX)} characters or fewer.`)
      return
    }
    if (!typedOk) return
    setPending(true)
    setProblem(null)
    try {
      if (suspended) await restoreAccess(client, target)
      else await suspendAccess(client, target, reason)
      setOpen(false)
      setReason('')
      setTyped('')
      await client.invalidateQueries({ queryKey: eventAccessQueryKey(target.eventId) })
      onChanged(
        suspended
          ? `AI is back on for ${who}.`
          : `AI is paused for ${who}. Their next prompt says so.`,
      )
    } catch (error) {
      setProblem(errorMessage(error))
    } finally {
      setPending(false)
    }
  }

  const action = suspended ? 'Restore AI' : 'Pause AI'
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        setOpen(next)
        if (!next) {
          setProblem(null)
          setReasonError(undefined)
          setTyped('')
        }
      }}
    >
      {!controlled && (
        <DialogTrigger asChild>
          <Button size="sm" variant="outline" aria-label={`${action} for ${name}`}>
            {suspended ? <PlayIcon aria-hidden="true" /> : <PauseIcon aria-hidden="true" />}
            {action}
          </Button>
        </DialogTrigger>
      )}
      <DialogContent>
        <form
          noValidate
          className="grid gap-4"
          onSubmit={(e) => {
            void submit(e)
          }}
        >
          <DialogHeader>
            <DialogTitle>
              {suspended ? `Restore AI for ${name}?` : `Pause AI for ${name}?`}
            </DialogTitle>
            <DialogDescription>
              {suspended
                ? `Claude works again in Creator for ${who} within a minute.`
                : isTeam
                  ? `Within a minute, Creator tells ${who} that their AI is paused and to talk to an organiser. Nothing else changes, and you can restore it at any time.`
                  : `Within a minute, Creator tells ${who} that their AI is paused and to talk to an organiser. It stays paused for this whole event, even if they move to another team. You can restore it at any time.`}
            </DialogDescription>
          </DialogHeader>
          {!suspended && (
            <FormField
              label="Reason"
              description="Optional. Visible to managers; deleted when the pause is lifted or the account is deleted."
              error={reasonError}
            >
              <Textarea
                value={reason}
                rows={3}
                maxLength={SUSPEND_REASON_MAX * 2}
                onChange={(e) => {
                  setReason(e.target.value)
                  if (reasonError && e.target.value.trim().length <= SUSPEND_REASON_MAX)
                    setReasonError(undefined)
                }}
              />
            </FormField>
          )}
          {needsTyping && (
            <FormField
              label={
                <>
                  Type <span className="font-mono font-semibold">{name}</span> to confirm
                </>
              }
            >
              <Input
                value={typed}
                autoComplete="off"
                spellCheck={false}
                onChange={(e) => {
                  setTyped(e.target.value)
                }}
              />
            </FormField>
          )}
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
              variant={suspended ? 'default' : 'destructive'}
              busy={pending}
              disabled={!typedOk}
            >
              {pending ? 'Saving…' : suspended ? 'Restore AI' : 'Pause AI'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

/** "AI paused" and who paused it, for a team or a person. */
export function PausedNote({
  suspension,
  timeZone,
}: {
  suspension: Suspension | null
  timeZone: string
}) {
  if (!suspension) return null
  return (
    <span className="flex flex-col gap-1">
      <Badge variant="warning">AI paused</Badge>
      <span className="max-w-prose text-xs text-muted-foreground">
        {pausedLine(suspension, timeZone)}
      </span>
    </span>
  )
}

function memberRole(member: MemberAccess): string {
  const role = member.role === 'leader' ? 'Team leader' : 'Member'
  return member.is_builder ? `${role}, builder` : `${role}, web only`
}

/** A team's members with Pause / Restore for each builder (in the team's detail panel). */
export function MemberAccessList({
  eventId,
  team,
  timeZone,
  onChanged,
}: {
  eventId: string
  team: TeamAccess
  timeZone: string
  onChanged: (words: string) => void
}) {
  return (
    <ul className="grid divide-y rounded-lg border" aria-label={`Members of ${team.name}`}>
      {team.members.map((m) => (
        <li
          key={m.user_id}
          data-testid={`member-${m.user_id}`}
          className="flex flex-wrap items-center justify-between gap-3 p-3"
        >
          <span className="flex min-w-0 items-start gap-3">
            <Avatar name={m.display_name} size="sm" />
            <span className="flex min-w-0 flex-col gap-1">
              <span className="font-medium">{m.display_name}</span>
              <span className="text-xs text-muted-foreground">{memberRole(m)}</span>
              <PausedNote suspension={m.suspension} timeZone={timeZone} />
            </span>
          </span>
          {(m.is_builder || m.suspension) && (
            <AccessDialog
              target={{ eventId, teamId: team.team_id, userId: m.user_id }}
              name={m.display_name}
              suspended={m.suspension !== null}
              isTeam={false}
              onChanged={onChanged}
            />
          )}
        </li>
      ))}
    </ul>
  )
}

/**
 * People whose AI access is paused but who are on no team right now (they left). It still
 * applies if they join a team of this event again, so managers can restore it here.
 */
export function OffTeamSuspensions({
  eventId,
  people,
  timeZone,
  onChanged,
}: {
  eventId: string
  people: OffTeam[]
  timeZone: string
  onChanged: (words: string) => void
}) {
  if (people.length === 0) return null
  return (
    <section aria-labelledby="off-team-heading" className="space-y-2">
      <h3 id="off-team-heading" className="font-semibold">
        Paused, not on a team now
      </h3>
      <p className="text-sm text-muted-foreground">
        These people left their team. Their AI access stays paused if they join a team of this event
        again.
      </p>
      <ul className="space-y-2">
        {people.map((p) => (
          <li
            key={p.user_id}
            data-testid={`off-team-${p.user_id}`}
            className="flex flex-wrap items-center justify-between gap-2 rounded-md border p-2"
          >
            <span className="flex flex-col gap-1">
              <span className="font-medium">{p.display_name}</span>
              <PausedNote suspension={p.suspension} timeZone={timeZone} />
            </span>
            <AccessDialog
              target={{ eventId, teamId: p.team_id, userId: p.user_id }}
              name={p.display_name}
              suspended
              isTeam={false}
              onChanged={onChanged}
            />
          </li>
        ))}
      </ul>
    </section>
  )
}
