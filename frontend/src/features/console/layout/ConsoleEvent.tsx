import { useId, useState, type ReactNode } from 'react'

import { Label } from '../../../components/ui/label'
import { inputClasses } from '../../../components/ui/styles'
import { useEvents } from '../../events/api'
import {
  ConsoleEventContext,
  defaultEvent,
  useConsoleEvent,
  type ConsoleEventState,
} from './console-event'

/** Loads the events you manage and shares the chosen one with the console (`useConsoleEvent`). */
export function ConsoleEventProvider({ children }: { children: ReactNode }) {
  const query = useEvents()
  const [chosen, setChosen] = useState('')
  const events = query.data ?? []
  const event = events.find((e) => e.id === chosen) ?? defaultEvent(events)
  const status = query.isPending ? 'loading' : query.isError ? 'error' : event ? 'ready' : 'none'
  const value: ConsoleEventState = {
    status,
    event,
    events,
    choose: setChosen,
    retry: () => void query.refetch(),
  }
  return <ConsoleEventContext.Provider value={value}>{children}</ConsoleEventContext.Provider>
}

/** The event switcher, shown only when the organiser manages more than one event. */
export function EventPicker() {
  const { events, event, choose } = useConsoleEvent()
  const id = useId()
  if (events.length < 2 || !event) return null
  return (
    <div className="grid max-w-sm gap-2">
      <Label htmlFor={id}>Event</Label>
      <select
        id={id}
        className={`${inputClasses} h-10`}
        value={event.id}
        onChange={(e) => {
          choose(e.target.value)
        }}
      >
        {events.map((e) => (
          <option key={e.id} value={e.id}>
            {e.name}
          </option>
        ))}
      </select>
    </div>
  )
}
