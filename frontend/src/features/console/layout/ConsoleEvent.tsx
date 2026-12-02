import { ChevronsUpDownIcon } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { useInRouterContext, useSearchParams } from 'react-router'

import { cn } from '../../../components/cn'
import { Button } from '../../../components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from '../../../components/ui/dropdown-menu'
import { LiveStatus } from '../../../components/ui/status-dot'
import { useEvents } from '../../events/api'
import {
  ConsoleEventContext,
  defaultEvent,
  EVENT_PARAM,
  eventStatus,
  rememberedEvent,
  rememberEvent,
  useConsoleEvent,
  type ConsoleEventState,
} from './console-event'

function useEventState(chosen: string | null, choose: (id: string) => void): ConsoleEventState {
  const query = useEvents()
  const events = query.data ?? []
  const event =
    events.find((e) => e.id === chosen) ??
    events.find((e) => e.id === rememberedEvent()) ??
    defaultEvent(events)
  const status = query.isPending ? 'loading' : query.isError ? 'error' : event ? 'ready' : 'none'
  return { status, event, events, choose, retry: () => void query.refetch() }
}

/** Inside the app: the chosen event lives in the address (`?event=`), remembered per browser. */
function RoutedProvider({ children }: { children: ReactNode }) {
  const [params, setParams] = useSearchParams()
  const value = useEventState(params.get(EVENT_PARAM), (id) => {
    rememberEvent(id)
    setParams(
      (current) => {
        const next = new URLSearchParams(current)
        next.set(EVENT_PARAM, id)
        // Anything open (a team drawer, a help request) belonged to the other event.
        next.delete('team')
        next.delete('request')
        return next
      },
      { preventScrollReset: true },
    )
  })
  return <ConsoleEventContext.Provider value={value}>{children}</ConsoleEventContext.Provider>
}

/** Outside a router (a panel rendered on its own in a test): the choice lives in state. */
function StateProvider({ children }: { children: ReactNode }) {
  const [chosen, setChosen] = useState<string | null>(null)
  const value = useEventState(chosen, (id) => {
    rememberEvent(id)
    setChosen(id)
  })
  return <ConsoleEventContext.Provider value={value}>{children}</ConsoleEventContext.Provider>
}

/** Loads the events you manage and shares the chosen one with the console (`useConsoleEvent`). */
export function ConsoleEventProvider({ children }: { children: ReactNode }) {
  return useInRouterContext() ? (
    <RoutedProvider>{children}</RoutedProvider>
  ) : (
    <StateProvider>{children}</StateProvider>
  )
}

/**
 * The one event picker (C-04/C-06, C-20), in the page header: the event's name and where it is
 * ("● Live" then "AI open until 17:21"). A menu of the events you manage when there is more than one.
 */
export function EventPicker({ className }: { className?: string }) {
  const { events, event, choose } = useConsoleEvent()
  if (!event) return null
  const state = eventStatus(event)
  const face = (
    <>
      <span className="min-w-0 truncate font-medium">{event.name}</span>
      <LiveStatus status={state.status} className="max-sm:hidden">
        {state.text}
      </LiveStatus>
      {state.ai && (
        <span className="shrink-0 text-xs text-muted-foreground max-md:hidden">{state.ai}</span>
      )}
    </>
  )
  if (events.length < 2) {
    return (
      <div
        className={cn(
          'flex h-10 max-w-full min-w-0 items-center gap-2 rounded-lg border bg-subtle px-3 text-sm',
          className,
        )}
      >
        <span className="sr-only">Event: </span>
        {face}
        <span className="sr-only sm:hidden">, {state.text}</span>
        {state.ai && <span className="sr-only md:hidden">, {state.ai}</span>}
      </div>
    )
  }
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          variant="outline"
          className={cn('max-w-full min-w-0 justify-start', className)}
          aria-label={`Event: ${event.name}, ${state.text}${state.ai ? `, ${state.ai}` : ''}. Change event`}
        >
          {face}
          <ChevronsUpDownIcon aria-hidden="true" className="ml-auto text-muted-foreground" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-80 max-w-[calc(100vw-2rem)]">
        <DropdownMenuLabel>Events you manage</DropdownMenuLabel>
        <DropdownMenuRadioGroup value={event.id} onValueChange={choose}>
          {events.map((e) => {
            const s = eventStatus(e)
            return (
              <DropdownMenuRadioItem key={e.id} value={e.id} className="items-start py-2">
                <span className="grid min-w-0 gap-1">
                  <span className="truncate font-medium">{e.name}</span>
                  <span className="flex flex-wrap items-center gap-x-2">
                    <LiveStatus status={s.status}>{s.text}</LiveStatus>
                    {s.ai && <span className="text-xs text-muted-foreground">{s.ai}</span>}
                  </span>
                </span>
              </DropdownMenuRadioItem>
            )
          })}
        </DropdownMenuRadioGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
