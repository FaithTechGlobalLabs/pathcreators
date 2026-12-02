import { z } from 'zod'

import type { EventChanges, EventInput, EventItem } from './api'
import { isTimeZone, isoToWallTime, wallTimeToInstant, wallTimeToIso } from './timezone'

/**
 * The event form's rules. They mirror the API's (backend `domain/events/validation.py`) word for
 * word, so people see the problem next to the field before they press Save. The API checks
 * again; if it disagrees (a clock that is off, say), its messages show next to the fields too.
 */

export const LIMITS = {
  maxTeams: 1_000,
  maxTeamSize: 20,
  aiTokens: 10_000_000_000,
  aiRequests: 10_000_000,
  designRequests: 1_000_000,
  spendCap: 100_000,
  eventLengthMs: 31 * 24 * 60 * 60 * 1000,
  earlyAccessMs: 7 * 24 * 60 * 60 * 1000,
  minWindowMs: 60 * 60 * 1000,
} as const

/** How teams brainstorm in Miro (ADR-007): their own board each, or frames on one board. */
export const MIRO_MODES = ['board_per_team', 'frame_per_team'] as const

const number = (value: number) => value.toLocaleString('en-US')

function whole(what: string, low: number, high: number) {
  const range = `${what} has to be between ${number(low)} and ${number(high)}.`
  return z
    .number({ error: `Enter ${what.toLowerCase()} as a number.` })
    .int({ error: range })
    .min(low, { error: range })
    .max(high, { error: range })
}

const when = z
  .string()
  .min(1, { error: 'Pick a date and time.' })
  .regex(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/, { error: 'Pick a date and time.' })

/**
 * The form's schema. `savedOpening` is the saved event's AI-access opening instant (ms) when
 * editing: like the API, "opens in the future" is checked only when the opening time changes.
 * `spendCapCeiling`: the saved cap, when the spend cap may only go down (an event manager after
 * AI access opened).
 */
export function eventFormSchema(savedOpening?: number, spendCapCeiling?: number) {
  return z
    .object({
      name: z
        .string()
        .transform((value) => value.replace(/\s+/g, ' ').trim())
        .pipe(
          z
            .string()
            .min(1, { error: 'Add a name for the event, like “Build Night Beirut”.' })
            .max(120, { error: 'Use 120 characters or fewer for the name.' }),
        ),
      timezone: z.string().refine(isTimeZone, {
        error: "Pick the event's time zone from the list, like Asia/Beirut.",
      }),
      starts_at: when,
      ends_at: when,
      build_starts_at: when,
      window_opens_at: when,
      window_closes_at: when,
      max_teams: whole('The number of teams', 1, LIMITS.maxTeams),
      max_team_size: whole('The team size', 1, LIMITS.maxTeamSize),
      ai_tokens: whole('AI tokens per team', 0, LIMITS.aiTokens),
      ai_requests: whole('AI requests per team', 0, LIMITS.aiRequests),
      design_requests: whole('Design searches per team', 0, LIMITS.designRequests),
      spend_cap_usd: whole('The spend cap per team, in US dollars,', 1, LIMITS.spendCap),
      auto_approve_teams: z.boolean(),
      miro_mode: z.enum(MIRO_MODES),
    })
    .superRefine(
      (values, ctx) => {
        // Runs even when other fields are still empty or wrong (`when` below), so each rule
        // only looks at the times it needs, as soon as they are filled in. Times are read in
        // the event's time zone.
        const zone = typeof values.timezone === 'string' ? values.timezone : ''
        const at = (value: unknown) =>
          typeof value === 'string' ? wallTimeToInstant(value, zone) : Number.NaN
        const start = at(values.starts_at)
        const end = at(values.ends_at)
        const build = at(values.build_starts_at)
        const open = at(values.window_opens_at)
        const close = at(values.window_closes_at)
        const ok = (...times: number[]) => times.every((time) => !Number.isNaN(time))
        const problem = (path: keyof typeof values, message: string) => {
          ctx.addIssue({ code: 'custom', path: [path], message })
        }

        if (ok(start, end) && end <= start)
          problem('ends_at', 'The event has to end after it starts.')
        else if (ok(start, end) && end - start > LIMITS.eventLengthMs)
          problem('ends_at', 'An event can last up to 31 days. Check the end date.')

        if ((ok(build, start) && build < start) || (ok(build, end) && build >= end))
          problem(
            'build_starts_at',
            'Building has to start during the event: at or after its start, and before its end.',
          )

        if (ok(open) && open !== savedOpening && open <= Date.now())
          problem('window_opens_at', 'AI access has to open in the future.')
        else if (ok(open, build) && open > build)
          problem(
            'window_opens_at',
            'AI access has to open by the time building starts, so teams can use Claude.',
          )
        else if (ok(open, start) && open < start - LIMITS.earlyAccessMs)
          problem('window_opens_at', 'AI access can open at most 7 days before the event starts.')

        // Once AI access opens, only an admin may raise the spend cap (R-20, #32).
        if (
          spendCapCeiling !== undefined &&
          typeof values.spend_cap_usd === 'number' &&
          values.spend_cap_usd > spendCapCeiling
        )
          problem('spend_cap_usd', 'Only an admin can raise this now. You can still lower it.')

        if (ok(close, open) && close <= open)
          problem('window_closes_at', 'AI access has to close after it opens.')
        else if (ok(close, open) && close - open < LIMITS.minWindowMs)
          problem('window_closes_at', 'AI access has to stay open for at least 1 hour.')
        else if (ok(close, build) && close <= build)
          problem('window_closes_at', 'AI access has to stay open after building starts.')
        else if (ok(close, end) && close > end)
          problem('window_closes_at', 'AI access has to close by the time the event ends.')
      },
      { when: () => true },
    )
}

type Schema = ReturnType<typeof eventFormSchema>

/** What the inputs hold: times as `datetime-local` strings in the event's zone, numbers. */
export type EventFormInput = z.input<Schema>
export type EventFormValues = z.output<Schema>
export type EventFormField = keyof EventFormInput

const TIME_FIELDS = [
  'starts_at',
  'ends_at',
  'build_starts_at',
  'window_opens_at',
  'window_closes_at',
] as const

/** API field names (`default_quotas.ai_tokens`) to form fields (`ai_tokens`). */
export function formFieldOf(apiField: string): EventFormField | null {
  const name = apiField.startsWith('default_quotas.') ? apiField.slice(15) : apiField
  return name in NEW_EVENT_DEFAULTS ? (name as EventFormField) : null
}

export function newEventDefaults(timezone: string): EventFormInput {
  return { ...NEW_EVENT_DEFAULTS, timezone }
}

const NEW_EVENT_DEFAULTS: EventFormInput = {
  name: '',
  timezone: 'UTC',
  starts_at: '',
  ends_at: '',
  build_starts_at: '',
  window_opens_at: '',
  window_closes_at: '',
  max_teams: 20,
  max_team_size: 6,
  ai_tokens: 2_000_000,
  ai_requests: 2_000,
  design_requests: 200,
  spend_cap_usd: 50,
  // D-11: manual approval for the pilot and the first event.
  auto_approve_teams: false,
  // D-03 / ADR-007: a board per team unless the Miro plan can't allow it.
  miro_mode: 'board_per_team',
}

export function formValuesOf(event: EventItem): EventFormInput {
  const wall = (iso: string) => isoToWallTime(iso, event.timezone)
  return {
    name: event.name,
    timezone: event.timezone,
    starts_at: wall(event.starts_at),
    ends_at: wall(event.ends_at),
    build_starts_at: wall(event.build_starts_at),
    window_opens_at: wall(event.window_opens_at),
    window_closes_at: wall(event.window_closes_at),
    max_teams: event.max_teams,
    max_team_size: event.max_team_size,
    ai_tokens: event.default_quotas.ai_tokens,
    ai_requests: event.default_quotas.ai_requests,
    design_requests: event.default_quotas.design_requests,
    spend_cap_usd: event.spend_cap_usd,
    auto_approve_teams: event.auto_approve_teams,
    miro_mode: event.miro_mode,
  }
}

export function toEventInput(values: EventFormValues): EventInput {
  const iso = (wall: string) => wallTimeToIso(wall, values.timezone)
  return {
    name: values.name,
    timezone: values.timezone,
    starts_at: iso(values.starts_at),
    ends_at: iso(values.ends_at),
    build_starts_at: iso(values.build_starts_at),
    window_opens_at: iso(values.window_opens_at),
    window_closes_at: iso(values.window_closes_at),
    max_teams: values.max_teams,
    max_team_size: values.max_team_size,
    default_quotas: {
      ai_tokens: values.ai_tokens,
      ai_requests: values.ai_requests,
      design_requests: values.design_requests,
    },
    spend_cap_usd: values.spend_cap_usd,
    auto_approve_teams: values.auto_approve_teams,
    miro_mode: values.miro_mode,
  }
}

/**
 * Only the fields the person changed, so an edit never rewrites what they didn't touch. A new
 * time zone moves every time (the wall-clock times stay as typed), so all times are sent.
 */
export function toEventChanges(
  values: EventFormValues,
  dirty: Partial<Record<EventFormField, boolean | undefined>>,
): EventChanges {
  const full = toEventInput(values)
  const changes: EventChanges = {}
  if (dirty.name) changes.name = full.name
  if (dirty.timezone) changes.timezone = full.timezone
  for (const field of TIME_FIELDS) if (dirty[field] || dirty.timezone) changes[field] = full[field]
  if (dirty.max_teams) changes.max_teams = full.max_teams
  if (dirty.max_team_size) changes.max_team_size = full.max_team_size
  if (dirty.spend_cap_usd) changes.spend_cap_usd = full.spend_cap_usd
  if (dirty.auto_approve_teams) changes.auto_approve_teams = full.auto_approve_teams
  if (dirty.miro_mode) changes.miro_mode = full.miro_mode
  const quotas: NonNullable<EventChanges['default_quotas']> = {}
  if (dirty.ai_tokens) quotas.ai_tokens = values.ai_tokens
  if (dirty.ai_requests) quotas.ai_requests = values.ai_requests
  if (dirty.design_requests) quotas.design_requests = values.design_requests
  if (Object.keys(quotas).length) changes.default_quotas = quotas
  return changes
}
