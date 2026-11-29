import type { ReactNode } from 'react'

import { ConsoleEventProvider, EventPicker } from './ConsoleEvent'

/** The console frame: its heading, the event switcher, then the overview and the panels. */
export function ConsoleLayout({ children }: { children: ReactNode }) {
  return (
    <ConsoleEventProvider>
      <div className="space-y-6">
        <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
          <h1 className="text-2xl font-semibold">Event console</h1>
          <EventPicker />
        </div>
        {children}
      </div>
    </ConsoleEventProvider>
  )
}
