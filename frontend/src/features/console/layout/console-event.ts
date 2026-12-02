import { createContext, useContext } from 'react'

import type { Status } from '../../../components/ui/status-dot'
import type { EventItem } from '../../events/api'
import { sectionById, type ConsoleSectionId } from '../sections'
import { EVENT_PHASE } from '../../../lib/status-labels'

/**
 * The event the console is looking at, shared by every section (`useConsoleEvent()`). It is
 * chosen once, in the page header, and held in the address (`?event=<id>`), so a link or a
 * reload opens the same event (C-06). Without one: the event last looked at in this browser,
 * else the event that is on now, else the next one, else the most recent.
 */
export interface ConsoleEventState {
  status: 'loading' | 'error' | 'none' | 'ready'
  event?: EventItem
  events: EventItem[]
  choose: (id: string) => void
  retry: () => void
}

export const ConsoleEventContext = createContext<ConsoleEventState | null>(null)

/** The event that is on now, else the next one, else the most recent (the list is soonest first). */
export function defaultEvent(events: EventItem[]): EventItem | undefined {
  return (
    events.find((e) => e.status === 'open') ??
    events.find((e) => e.status === 'upcoming') ??
    events.at(-1)
  )
}

export const EVENT_PARAM = 'event'
export const EVENT_STORAGE_KEY = 'pathcreators-console-event'

export function rememberEvent(id: string) {
  try {
    localStorage.setItem(EVENT_STORAGE_KEY, id)
  } catch {
    // Private mode or storage full: the address still holds it.
  }
}

export function rememberedEvent(): string | null {
  try {
    return localStorage.getItem(EVENT_STORAGE_KEY)
  } catch {
    return null
  }
}

export function useConsoleEvent(): ConsoleEventState {
  const value = useContext(ConsoleEventContext)
  if (!value) throw new Error('useConsoleEvent needs a ConsoleEventProvider (the console layout)')
  return value
}

/**
 * The chosen event, for a panel: the console layout only renders panels once it has loaded,
 * so this never returns nothing inside one.
 */
export function useChosenEvent(): EventItem {
  const { event } = useConsoleEvent()
  if (!event) throw new Error('useChosenEvent is for panels: the layout renders them with an event')
  return event
}

/** A link to a console section for `eventId`, with any extra query (`{ team: id }`). */
export function sectionHref(
  section: ConsoleSectionId,
  eventId?: string,
  query: Record<string, string> = {},
): string {
  const params = new URLSearchParams(eventId ? { [EVENT_PARAM]: eventId, ...query } : query)
  const search = params.toString()
  return `${sectionById(section).to}${search ? `?${search}` : ''}`
}

function shortTime(iso: string, timeZone: string, withDay: boolean): string {
  return new Intl.DateTimeFormat('en-GB', {
    timeZone,
    ...(withDay ? { day: 'numeric', month: 'short' } : {}),
    hour: '2-digit',
    minute: '2-digit',
  }).format(new Date(iso))
}

function sameDay(a: Date, b: Date, timeZone: string): boolean {
  const day = new Intl.DateTimeFormat('en-CA', { timeZone, dateStyle: 'short' })
  return day.format(a) === day.format(b)
}

/** Where an event is, in a few words: "Live · AI closes 17:21", "Starts 10 Mar", "Ended". */
export function eventStatus(event: EventItem, now = new Date()): { status: Status; text: string } {
  const tz = event.timezone
  if (event.status === 'open') {
    const closes = event.window_closes_at
    if (!closes || Number.isNaN(Date.parse(closes)))
      return { status: 'success', text: EVENT_PHASE.live }
    const withDay = !sameDay(new Date(closes), now, tz)
    return {
      status: 'success',
      text: `${EVENT_PHASE.live} · AI closes ${shortTime(closes, tz, withDay)}`,
    }
  }
  if (event.status === 'upcoming') {
    if (Number.isNaN(Date.parse(event.starts_at)))
      return { status: 'pending', text: EVENT_PHASE.upcoming }
    const starts = new Intl.DateTimeFormat('en-GB', {
      timeZone: tz,
      day: 'numeric',
      month: 'short',
    }).format(new Date(event.starts_at))
    return { status: 'pending', text: `Starts ${starts}` }
  }
  return { status: 'idle', text: EVENT_PHASE.ended }
}
