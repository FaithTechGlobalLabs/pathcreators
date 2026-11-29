import { createContext, useContext } from 'react'

import type { EventItem } from '../../events/api'

/**
 * The event the console is looking at, shared by the overview and any panel that wants it
 * (`useConsoleEvent()`). Defaults to the event that is on now, else the next one, else the most
 * recent; the organiser can switch when they manage more than one (`ConsoleEvent.tsx`).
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

export function useConsoleEvent(): ConsoleEventState {
  const value = useContext(ConsoleEventContext)
  if (!value) throw new Error('useConsoleEvent needs a ConsoleEventProvider (the console layout)')
  return value
}
