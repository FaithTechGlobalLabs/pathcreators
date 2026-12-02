import { useQueryClient } from '@tanstack/react-query'
import { ClockIcon, PowerOffIcon } from 'lucide-react'

import { Countdown } from '../../../components/ui/countdown'
import { FormField } from '../../../components/ui/form-field'
import { Input } from '../../../components/ui/input'
import { closeWindow, extendWindow, type EventItem } from '../../events/api'
import { formatDateTime } from '../../events/format'
import { isoToWallTime, wallTimeToInstant, wallTimeToIso } from '../../events/timezone'
import { useChosenEvent } from '../layout/console-event'
import { RowMenu } from '../layout/_row-menu'
import { ActionDialog, type ActionDef, type FieldsProps } from './_action-dialog'
import { useOpenAction, useRunAction } from './_action-status'
import { ActionStatus } from './_action-status-view'
import { refreshKeys } from './_actions-api'
import { REASON_MAX } from './_team-action-defs'

const HOUR = 60 * 60 * 1000
const EVENT_KEY = 'event'

function valid(iso: string | null | undefined): iso is string {
  return typeof iso === 'string' && !Number.isNaN(Date.parse(iso))
}

function windowText(event: EventItem): string {
  const tz = event.timezone
  if (!valid(event.window_closes_at)) {
    return event.status === 'open' ? 'AI access is open.' : 'AI access has closed.'
  }
  return event.status === 'open'
    ? `AI access is open until ${formatDateTime(event.window_closes_at, tz)}.`
    : valid(event.window_closed_early_at)
      ? `AI access was closed early, ${formatDateTime(event.window_closed_early_at, tz)}.`
      : `AI access closed ${formatDateTime(event.window_closes_at, tz)}.`
}

/** Before AI access opens (or without its times) there is nothing to close or extend. */
function hasWindow(event: EventItem): boolean {
  return event.status !== 'upcoming' && !Number.isNaN(Date.parse(event.window_closes_at))
}

/**
 * Where the event's AI access window is, in one line, with the time left while it is open
 * (OPS-02, EVT-03). The status of an event-wide action shows here too.
 */
export function EventWindow({ event }: { event: EventItem }) {
  const opensLater = event.status === 'upcoming'
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-lg border bg-card px-4 py-3 text-sm">
      <ClockIcon aria-hidden="true" className="size-4 text-muted-foreground" />
      <p className="font-medium">
        {opensLater
          ? valid(event.window_opens_at)
            ? `AI access opens ${formatDateTime(event.window_opens_at, event.timezone)}.`
            : 'AI access hasn’t opened yet.'
          : windowText(event)}
      </p>
      {event.status === 'open' && valid(event.window_closes_at) && (
        <Countdown
          to={event.window_closes_at}
          suffix="left"
          warnBelowMinutes={60}
          className="text-muted-foreground"
        />
      )}
      <ActionStatus id={EVENT_KEY} className="basis-full" />
    </div>
  )
}

/**
 * The event-wide actions, in the page header: keep AI access open longer (which also reopens
 * it after an early close), and in "⋯" close it now (C-09: type the event's name). Builders
 * follow within seconds.
 */
export function EventHeaderActions() {
  const event = useChosenEvent()
  const client = useQueryClient()
  const run = useRunAction()
  const openAction = useOpenAction()
  if (!hasWindow(event)) return null
  const closeNow: ActionDef = {
    label: 'Close AI access now',
    icon: <PowerOffIcon aria-hidden="true" />,
    config: {
      title: `Close AI access for ${event.name} now?`,
      description:
        "Every builder's next Claude Code prompt says the event is closed. Their code stays safe in their team repos. You can reopen it by keeping AI access open longer.",
      impact: `Every builder at ${event.name} loses AI on their next prompt.`,
      confirmText: event.name,
      reason: {
        label: 'Reason',
        help: "Optional. It goes in the event's audit log.",
        max: REASON_MAX,
      },
      confirmLabel: 'Close AI access',
      pendingLabel: 'Closing…',
      destructive: true,
      onConfirm: (reason) =>
        run({
          key: EVENT_KEY,
          pending: 'Closing AI access…',
          done: 'AI access is closed. Builders see "event closed" on their next prompt.',
          call: () => closeWindow(client, event.id, reason),
          refresh: refreshKeys(event.id),
        }),
    },
  }
  return (
    <>
      <ExtendAction event={event} />
      {event.status === 'open' && (
        <RowMenu
          label="More event actions"
          variant="outline"
          items={[
            {
              label: 'Close AI access now…',
              icon: <PowerOffIcon aria-hidden="true" />,
              destructive: true,
              onSelect: () => {
                openAction(closeNow)
              },
            },
          ]}
        />
      )}
    </>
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
      variant="outline"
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
