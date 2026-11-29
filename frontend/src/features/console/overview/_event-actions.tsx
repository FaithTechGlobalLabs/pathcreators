import { useQueryClient } from '@tanstack/react-query'
import { ClockIcon, PowerOffIcon } from 'lucide-react'

import { FormField } from '../../../components/ui/form-field'
import { Input } from '../../../components/ui/input'
import { closeWindow, extendWindow, type EventItem } from '../../events/api'
import { formatDateTime } from '../../events/format'
import { isoToWallTime, wallTimeToInstant, wallTimeToIso } from '../../events/timezone'
import { ActionDialog, type FieldsProps } from './_action-dialog'
import { useRunAction } from './_action-status'
import { ActionStatus } from './_action-status-view'
import { refreshKeys } from './_actions-api'
import { REASON_MAX } from './_team-actions'

const HOUR = 60 * 60 * 1000
const EVENT_KEY = 'event'

/**
 * The event-wide actions on the console (OPS-02 "close", EVT-03): close AI access now, or keep
 * it open longer (which also reopens it after an early close). Builders follow within seconds.
 */
export function EventActions({ event }: { event: EventItem }) {
  // Nothing to close or extend before AI access opens (or without its times).
  if (event.status === 'upcoming' || Number.isNaN(Date.parse(event.window_closes_at))) return null
  const tz = event.timezone
  return (
    <div className="flex flex-col gap-2 rounded-md border p-3 sm:flex-row sm:items-center sm:justify-between">
      <div>
        <p className="text-sm font-medium">
          {event.status === 'open'
            ? `AI access is open until ${formatDateTime(event.window_closes_at, tz)}.`
            : event.window_closed_early_at
              ? `AI access was closed early, ${formatDateTime(event.window_closed_early_at, tz)}.`
              : `AI access closed ${formatDateTime(event.window_closes_at, tz)}.`}
        </p>
        <ActionStatus id={EVENT_KEY} />
      </div>
      <div className="flex flex-wrap gap-2">
        {event.status === 'open' && <CloseNowAction event={event} />}
        <ExtendAction event={event} />
      </div>
    </div>
  )
}

function CloseNowAction({ event }: { event: EventItem }) {
  const client = useQueryClient()
  const run = useRunAction()
  return (
    <ActionDialog
      label="Close AI access now"
      icon={<PowerOffIcon aria-hidden="true" />}
      title={`Close AI access for ${event.name} now?`}
      description="Every builder's next Claude Code prompt says the event is closed. Their code stays safe in their team repos. You can reopen it by keeping AI access open longer."
      reason={{
        label: 'Reason',
        help: "Optional. It goes in the event's audit log.",
        max: REASON_MAX,
      }}
      confirmLabel="Close AI access"
      pendingLabel="Closing…"
      destructive
      onConfirm={(reason) =>
        run({
          key: EVENT_KEY,
          pending: 'Closing AI access…',
          done: 'AI access is closed. Builders see "event closed" on their next prompt.',
          call: () => closeWindow(client, event.id, reason),
          refresh: refreshKeys(event.id),
        })
      }
    />
  )
}

function ClosingTimeField({ errors, values, set }: FieldsProps) {
  const tz = String(values.tz)
  return (
    <FormField label={`New closing time (${tz})`} error={errors.closes_at} required>
      <Input
        type="datetime-local"
        value={String(values.closesAt)}
        max={String(values.max)}
        onChange={(e) => {
          set({ closesAt: e.target.value })
        }}
      />
    </FormField>
  )
}

function ExtendAction({ event }: { event: EventItem }) {
  const client = useQueryClient()
  const run = useRunAction()
  const tz = event.timezone
  return (
    <ActionDialog
      label="Keep AI access open longer"
      icon={<ClockIcon aria-hidden="true" />}
      title="Keep AI access open longer"
      description={`Pick the new closing time, in ${event.name}'s time zone (${tz}). It can be up to ${formatDateTime(event.window_latest_close, tz)}.`}
      initial={() => {
        // An hour after the later of now and the current close.
        const from = Math.max(Date.parse(event.window_closes_at), Date.now())
        return {
          tz,
          closesAt: isoToWallTime(new Date(from + HOUR).toISOString(), tz),
          max: isoToWallTime(event.window_latest_close, tz),
        }
      }}
      Fields={ClosingTimeField}
      validate={(values) => {
        const instant = wallTimeToInstant(String(values.closesAt), tz)
        if (Number.isNaN(instant)) return { closes_at: 'Give a full date and time.' }
        if (instant <= Date.now()) return { closes_at: 'Pick a time in the future.' }
        return undefined
      }}
      reason={{
        label: 'Reason',
        help: "Optional. It goes in the event's audit log.",
        max: REASON_MAX,
      }}
      confirmLabel="Keep it open"
      pendingLabel="Saving…"
      onConfirm={(reason, values) => {
        const closesAt = wallTimeToIso(String(values.closesAt), tz)
        return run({
          key: EVENT_KEY,
          pending: 'Moving the closing time…',
          done: `AI access now stays open until ${formatDateTime(closesAt, tz)}.`,
          call: () => extendWindow(client, event.id, closesAt, reason),
          refresh: refreshKeys(event.id),
        })
      }}
    />
  )
}
