/**
 * ONE status vocabulary (#23): the words for an app's deploy state, a team's AI budget and an
 * event's phase, the same on home, the team page and the console. Use these instead of writing
 * the words again; a screen may add detail after them ("Live", then "AI open until 17:21").
 */
import type { Status } from '../components/ui/status-dot'

/** A team's app: never deployed, a deploy running, live, or the last deploy failed. */
export const DEPLOY_STATUS = {
  never_deployed: 'Not deployed yet',
  deploying: 'Deploying',
  live: 'Live',
  failed: 'Failed',
} as const

export type DeployStatusKey = keyof typeof DEPLOY_STATUS

/** A team's AI budget, by the API's `status` (`ok`, `near_limit`, `reached`). */
export const AI_BUDGET_STATUS = {
  ok: 'OK',
  near_limit: 'Getting close',
  reached: 'Limit reached',
} as const

export type AIBudgetStatusKey = keyof typeof AI_BUDGET_STATUS

/** The words a budget meter says: "OK" under the warning threshold, then the other two. */
export const AI_BUDGET_METER_TEXT = {
  ok: AI_BUDGET_STATUS.ok,
  warn: AI_BUDGET_STATUS.near_limit,
  danger: AI_BUDGET_STATUS.reached,
} as const

/** An event: not started, on, or over. */
export const EVENT_PHASE = {
  upcoming: 'Upcoming',
  live: 'Live',
  ended: 'Ended',
} as const

export type EventPhaseKey = keyof typeof EVENT_PHASE

/** The API's word for an ended event (`event_phase`/`phase`: upcoming, live, past). */
export type ApiEventPhase = 'upcoming' | 'live' | 'past'

/** The dot beside a phase: green while it's on, amber before, grey after. */
export const EVENT_PHASE_DOT = {
  upcoming: 'pending',
  live: 'success',
  ended: 'idle',
} as const satisfies Record<EventPhaseKey, Status>

/** What the event-phase rule needs: the event's dates and, when known, its AI access times. */
export interface EventTimes {
  starts_at: string
  ends_at: string
  window_opens_at?: string | null
  window_closes_at?: string | null
}

function at(now: number | Date): number {
  return typeof now === 'number' ? now : now.getTime()
}

/** AI access is open now (its times are known, and now is between them). */
function aiOpen(event: EventTimes, now: number): boolean {
  if (!event.window_opens_at || !event.window_closes_at) return false
  return Date.parse(event.window_opens_at) <= now && now < Date.parse(event.window_closes_at)
}

/**
 * THE event-phase rule, used on every screen (events list, event page, console, home, team
 * page) and by the API (`phase_of`):
 *
 * - **Upcoming** before the event starts (even if AI access opened early for set-up);
 * - **Live** between its start and end, or while AI access is extended past the end;
 * - **Ended** after that.
 *
 * AI access is a separate line (`aiAccessLine`): closing it early never ends the event.
 */
export function eventPhase(event: EventTimes, now: number | Date = Date.now()): EventPhaseKey {
  const t = at(now)
  if (t < Date.parse(event.starts_at)) return 'upcoming'
  if (t < Date.parse(event.ends_at)) return 'live'
  return aiOpen(event, t) ? 'live' : 'ended'
}

/** The API's phase in the shared words' keys ('past' is 'ended'). */
export function phaseFromApi(phase: ApiEventPhase): EventPhaseKey {
  return phase === 'past' ? 'ended' : phase
}

/** Where AI access is: not open yet, open, or closed. Null if its times aren't known. */
export type AIAccessKey = 'before' | 'open' | 'closed'

export function aiAccess(event: EventTimes, now: number | Date = Date.now()): AIAccessKey | null {
  if (!event.window_opens_at || !event.window_closes_at) return null
  const t = at(now)
  if (t < Date.parse(event.window_opens_at)) return 'before'
  return aiOpen(event, t) ? 'open' : 'closed'
}

/** "18:30" today in the event's zone, else "Sat 10 Mar, 18:30". */
export function eventClock(iso: string, timeZone: string, now: number | Date = Date.now()): string {
  const when = new Date(iso)
  const day = new Intl.DateTimeFormat('en-CA', { timeZone, dateStyle: 'short' })
  const sameDay = day.format(when) === day.format(new Date(at(now)))
  return new Intl.DateTimeFormat('en-GB', {
    timeZone,
    ...(sameDay ? {} : { weekday: 'short', day: 'numeric', month: 'short' }),
    hour: '2-digit',
    minute: '2-digit',
  }).format(when)
}

/**
 * The AI access line, beside the phase and never instead of it: "AI opens Sat 10 Mar, 15:00",
 * "AI open until 18:30", "AI closed" ("AI closed early" when an organiser closed it early).
 */
export function aiAccessLine(
  event: EventTimes & { timezone: string; closed_early?: boolean },
  now: number | Date = Date.now(),
): string | null {
  const state = aiAccess(event, now)
  if (!state || !event.window_opens_at || !event.window_closes_at) return null
  if (state === 'before')
    return `AI opens ${eventClock(event.window_opens_at, event.timezone, now)}`
  if (state === 'open')
    return `AI open until ${eventClock(event.window_closes_at, event.timezone, now)}`
  return event.closed_early ? 'AI closed early' : 'AI closed'
}
