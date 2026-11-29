import type { QueryClient, QueryKey } from '@tanstack/react-query'
import { createContext, useContext } from 'react'

import type { HostedDialog } from './_action-dialog'

/**
 * Optimistic status for console actions (E12.S2): the moment an action is confirmed its row says
 * what is happening ("Approving Lamplight…") and the cached overview shows the expected outcome;
 * once the API answers, everything the console shows is refetched, so the screen ends on what
 * the server says. A refusal puts the row back and the dialog explains it.
 */
export interface ActionSpec {
  /** Whose status line shows it: a team id, or `event` for event-wide actions. */
  key: string
  pending: string
  /** What to say once it worked; given the API's answer when it depends on it. */
  done: string | ((answer: unknown) => string)
  /** Apply the expected outcome to the cache; return how to undo it. */
  optimistic?: (client: QueryClient) => (() => void) | undefined
  /** Queries to stop before the optimistic change, so an answer in flight can't overwrite it. */
  cancel?: QueryKey[]
  call: () => Promise<unknown>
  /** Refetched once the API answers (and after a refusal too). */
  refresh: QueryKey[]
}

export interface Status {
  state: 'pending' | 'done'
  text: string
}

export interface ActionStatusValue {
  statuses: Readonly<Record<string, Status>>
  run: (spec: ActionSpec) => Promise<void>
  /** Open a confirmation in the host, where it outlives the button that opened it. */
  openDialog: (dialog: HostedDialog) => void
}

export const ActionStatusContext = createContext<ActionStatusValue | null>(null)

export function useRunAction() {
  const value = useContext(ActionStatusContext)
  if (!value) throw new Error('useRunAction needs an ActionStatusProvider')
  return value.run
}
