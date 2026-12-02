import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { LaptopIcon } from 'lucide-react'

import { Badge } from '../../components/ui/badge'
import { Button } from '../../components/ui/button'
import { ConfirmButton } from '../../components/ui/confirm-dialog'
import { EmptyState } from '../../components/ui/empty-state'
import { Skeleton } from '../../components/ui/skeleton'
import { toast } from '../../components/ui/toast'
import {
  deviceErrorMessage,
  fetchSignIns,
  revokeSignIn,
  SIGN_INS_KEY,
  type CreatorSignIn,
} from './api'

const dateTime = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' })

/** "5 minutes ago", "yesterday", "3 days ago". */
function timeAgo(iso: string, now = Date.now()): string {
  const seconds = Math.round((new Date(iso).getTime() - now) / 1000)
  const rtf = new Intl.RelativeTimeFormat(undefined, { numeric: 'auto' })
  const steps: [Intl.RelativeTimeFormatUnit, number][] = [
    ['day', 86400],
    ['hour', 3600],
    ['minute', 60],
  ]
  for (const [unit, size] of steps) {
    if (Math.abs(seconds) >= size) return rtf.format(Math.round(seconds / size), unit)
  }
  return 'just now'
}

function computerName(signIn: CreatorSignIn): string {
  return signIn.device_name ?? signIn.client_name
}

/**
 * "Your devices" on the account page (T-16): the computers signed in to Creator with your
 * account, each with its team, when it signed in and was last used, and a Sign out that drops
 * its token at once (after a confirm). A builder can see and end every sign-in themselves.
 */
export function ConnectedComputers() {
  const client = useQueryClient()
  const list = useQuery({ queryKey: SIGN_INS_KEY, queryFn: fetchSignIns })
  const revoke = useMutation({
    mutationFn: (id: string) => revokeSignIn(client, id),
    onSuccess: (left) => {
      client.setQueryData(SIGN_INS_KEY, left)
    },
  })

  if (list.isPending) {
    return (
      <div aria-busy="true" className="grid gap-3">
        <p role="status" className="sr-only">
          Loading your computers…
        </p>
        {[0, 1].map((i) => (
          <div key={i} className="flex items-center gap-3">
            <Skeleton className="size-9 rounded-md" />
            <div className="grid flex-1 gap-2">
              <Skeleton className="h-4 w-2/5" />
              <Skeleton className="h-3 w-3/5" />
            </div>
          </div>
        ))}
      </div>
    )
  }
  if (list.isError) {
    return (
      <div className="flex flex-wrap items-center gap-3">
        <p role="alert" className="text-sm font-medium text-destructive">
          We couldn&apos;t load your computers. Check your internet connection, then try again.
        </p>
        <Button
          variant="outline"
          size="sm"
          onClick={() => {
            void list.refetch()
          }}
        >
          Try again
        </Button>
      </div>
    )
  }
  if (list.data.length === 0) {
    return (
      <EmptyState
        className="border-0 p-4"
        icon={<LaptopIcon />}
        title="No computers connected"
        description={
          <>
            When you run <code className="font-mono">creator login</code> on a computer and approve
            it, it shows here. You can sign it out at any time.
          </>
        }
      />
    )
  }
  return (
    <ul aria-label="Computers signed in to Creator" className="-my-2 min-w-0 divide-y">
      {list.data.map((signIn) => {
        const name = computerName(signIn)
        return (
          <li
            key={signIn.id}
            className="flex flex-col gap-3 py-3 sm:flex-row sm:items-center sm:justify-between"
          >
            <div className="flex min-w-0 gap-3">
              <div
                aria-hidden="true"
                className="flex size-9 shrink-0 items-center justify-center rounded-md border bg-subtle text-muted-foreground"
              >
                <LaptopIcon className="size-4" />
              </div>
              <div className="grid min-w-0 gap-0.5">
                <p className="flex flex-wrap items-center gap-2">
                  <span className="min-w-0 font-medium [overflow-wrap:anywhere] text-foreground">
                    {name}
                  </span>
                  {signIn.active ? (
                    <Badge variant="success" dot>
                      Active
                    </Badge>
                  ) : (
                    <Badge variant="neutral">Access ended</Badge>
                  )}
                </p>
                <p className="text-sm text-muted-foreground">
                  {signIn.device_name ? `${signIn.client_name}, for ` : 'For '}
                  {signIn.team.name} at {signIn.event_name}
                </p>
                <p className="text-sm text-muted-foreground">
                  Signed in on {dateTime.format(new Date(signIn.created_at))}.{' '}
                  {signIn.last_used_at
                    ? `Last used ${timeAgo(signIn.last_used_at)}.`
                    : 'Not used yet.'}
                </p>
              </div>
            </div>
            <ConfirmButton
              label="Sign out"
              accessibleLabel={`Sign out ${name}`}
              title="Sign out this computer?"
              description={
                <>
                  <strong>{name}</strong> stops working with Creator straight away. To use it again,
                  run <code className="font-mono">creator login</code> on it.
                </>
              }
              confirmLabel="Sign it out"
              pendingLabel="Signing out…"
              destructive
              describeError={deviceErrorMessage}
              onConfirm={async () => {
                await revoke.mutateAsync(signIn.id)
                toast.success(`${name} is signed out`)
              }}
            />
          </li>
        )
      })}
    </ul>
  )
}
