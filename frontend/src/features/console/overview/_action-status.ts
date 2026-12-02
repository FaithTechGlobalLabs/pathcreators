import type { QueryClient, QueryKey } from '@tanstack/react-query'
import { createContext, useContext } from 'react'

import type { ActionDef, HostedDialog } from './_action-dialog'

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

/**
 * Open an action from a menu item. The menu closes first and puts focus back on its button;
 * the dialog opens just after, so it returns focus to that button when it closes.
 */
export function useOpenAction() {
  const host = useContext(ActionStatusContext)
  return (action: ActionDef) => {
    // The menu's own button (the menu is labelled by it): focus goes back there afterwards.
    const menu = document.activeElement?.closest('[role="menu"]')
    const triggerId = menu?.getAttribute('aria-labelledby')
    const menuButton = triggerId ? document.getElementById(triggerId) : null
    requestAnimationFrame(() => {
      const trigger =
        menuButton ??
        (document.activeElement instanceof HTMLElement ? document.activeElement : null)
      host?.openDialog({
        id: action.accessibleLabel ?? action.label,
        trigger,
        config: action.config,
      })
    })
  }
}
