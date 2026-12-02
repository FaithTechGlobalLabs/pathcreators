import { useQueryClient } from '@tanstack/react-query'
import { useCallback, useContext, useMemo, useState, type ReactNode } from 'react'

import { cn } from '../../../components/cn'
import { toast } from '../../../components/ui/toast'
import { HostedActionDialog, type HostedDialog } from './_action-dialog'
import { ActionStatusContext, type ActionSpec, type Status } from './_action-status'

/**
 * Provides `useRunAction()` to the console overview (see `_action-status.ts`) and hosts the
 * open confirmation dialogs, so a dialog stays mounted until its request settles whatever the
 * optimistic change does to the button that opened it.
 */
export function ActionStatusProvider({ children }: { children: ReactNode }) {
  const client = useQueryClient()
  const [statuses, setStatuses] = useState<Record<string, Status>>({})
  const set = useCallback((key: string, status: Status | null) => {
    setStatuses((current) =>
      status
        ? { ...current, [key]: status }
        : Object.fromEntries(Object.entries(current).filter(([k]) => k !== key)),
    )
  }, [])

  const run = useCallback(
    async (spec: ActionSpec) => {
      set(spec.key, { state: 'pending', text: spec.pending })
      await Promise.all((spec.cancel ?? []).map((queryKey) => client.cancelQueries({ queryKey })))
      const undo = spec.optimistic?.(client)
      const refresh = () =>
        Promise.all(spec.refresh.map((queryKey) => client.invalidateQueries({ queryKey })))
      let answer: unknown
      try {
        answer = await spec.call()
      } catch (error) {
        undo?.()
        set(spec.key, null)
        void refresh()
        throw error
      }
      const done = typeof spec.done === 'function' ? spec.done(answer) : spec.done
      set(spec.key, { state: 'done', text: done })
      toast.success(done)
      await refresh()
    },
    [client, set],
  )

  const [dialogs, setDialogs] = useState<HostedDialog[]>([])
  const openDialog = useCallback((dialog: HostedDialog) => {
    setDialogs((current) => [...current.filter((d) => d.id !== dialog.id), dialog])
  }, [])

  const value = useMemo(() => ({ statuses, run, openDialog }), [statuses, run, openDialog])
  return (
    <ActionStatusContext.Provider value={value}>
      {children}
      {dialogs.map((dialog) => (
        <HostedActionDialog
          key={dialog.id}
          dialog={dialog}
          onClosed={() => {
            setDialogs((current) => current.filter((d) => d !== dialog))
          }}
        />
      ))}
    </ActionStatusContext.Provider>
  )
}

/** The latest action's status for `id`, read out politely by screen readers. */
export function ActionStatus({ id, className }: { id: string; className?: string }) {
  const status = useContext(ActionStatusContext)?.statuses[id]
  return (
    <p
      aria-live="polite"
      className={cn(
        'text-xs whitespace-normal',
        status?.state === 'pending' ? 'text-muted-foreground' : 'font-medium',
        !status && 'sr-only',
        className,
      )}
    >
      {status?.text}
    </p>
  )
}
