import { useQueryClient } from '@tanstack/react-query'
import { SearchIcon, ShieldCheckIcon, UserMinusIcon, UserPlusIcon, UsersIcon } from 'lucide-react'
import { useDeferredValue, useRef, useState } from 'react'

import { useCurrentUser } from '../../app/auth/session'
import { Alert, AlertDescription } from '../../components/ui/alert'
import { Badge } from '../../components/ui/badge'
import { Button } from '../../components/ui/button'
import { ConfirmDialog } from '../../components/ui/confirm-dialog'
import {
  DataTable,
  type DataTableColumn,
  type DataTableRowAction,
} from '../../components/ui/data-table'
import { EmptyState } from '../../components/ui/empty-state'
import { Input } from '../../components/ui/input'
import { PageHeader } from '../../components/ui/page-header'
import { Skeleton } from '../../components/ui/skeleton'
import { toast } from '../../components/ui/toast'
import { grantLabel, messageFor, revokeRole, usePeople, type Person, type PersonGrant } from './api'
import { GrantDialog } from './GrantDialog'

/** "3 Dec 2026", or "Never" for an account made ahead of the first sign-in. */
function signedIn(iso: string | null): string {
  if (!iso) return 'Never'
  return new Intl.DateTimeFormat('en-GB', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
  }).format(new Date(iso))
}

const name = (person: Person) => person.display_name || person.email

type Removing = { person: Person; grant: PersonGrant } | null

/**
 * /admin/people (#48): FaithTech admins give and take away the event-manager and admin roles,
 * without the command line. People with a role come first; search finds anyone else. Making
 * someone an admin, removing an admin, and removing the password of an account an invite link
 * set up all ask for the address to be typed. Every change is in the audit log.
 */
export function PeoplePage() {
  const me = useCurrentUser()
  const client = useQueryClient()
  const [search, setSearch] = useState('')
  const deferred = useDeferredValue(search)
  const people = usePeople(deferred)
  const [granting, setGranting] = useState<{ email: string } | null>(null)
  const [removing, setRemoving] = useState<Removing>(null)
  const [lastRemoving, setLastRemoving] = useState<Removing>(null)
  if (removing && removing !== lastRemoving) setLastRemoving(removing)
  const shownRemoving = removing ?? lastRemoving
  // A dialog opened from a row's "…" menu has no trigger of its own: focus goes back to the
  // menu's button when it closes (remembered while the menu item still has focus).
  const returnTo = useRef<HTMLElement | null>(null)
  const fromMenu = (open: () => void) => {
    const menu = document.activeElement?.closest('[role="menu"]')
    const triggerId = menu?.getAttribute('aria-labelledby')
    returnTo.current = triggerId ? document.getElementById(triggerId) : null
    requestAnimationFrame(open)
  }
  const restoreFocus = () => {
    const target = returnTo.current
    returnTo.current = null
    requestAnimationFrame(() => {
      if (target?.isConnected) target.focus()
    })
  }

  const columns: DataTableColumn<Person>[] = [
    {
      id: 'name',
      header: 'Name',
      rowHeader: true,
      sortValue: name,
      cell: (p) => (
        <span className="grid min-w-0">
          <span className="truncate font-medium">{name(p)}</span>
          {p.display_name && p.display_name !== p.email && (
            <span className="truncate text-sm text-muted-foreground">{p.email}</span>
          )}
        </span>
      ),
    },
    {
      id: 'roles',
      header: 'Roles',
      cell: (p) =>
        p.grants.length === 0 ? (
          <span className="text-muted-foreground">Participant</span>
        ) : (
          <span className="flex flex-wrap gap-1.5">
            {p.grants.map((g) => (
              <Badge
                key={`${g.role}-${g.event_id ?? 'all'}`}
                variant={g.role === 'admin' ? 'warning' : 'info'}
              >
                {grantLabel(g)}
              </Badge>
            ))}
          </span>
        ),
    },
    {
      id: 'account',
      header: 'Last sign-in',
      sortValue: (p) => p.last_sign_in_at ?? '',
      cell: (p) => (
        <span className="flex flex-wrap items-center gap-1.5">
          <span className="whitespace-nowrap">{signedIn(p.last_sign_in_at)}</span>
          {p.invite_unproven && <Badge variant="neutral">Address not proven</Badge>}
          {p.disabled && <Badge variant="destructive">Deleted</Badge>}
        </span>
      ),
    },
  ]

  const rowActions = (p: Person): DataTableRowAction<Person>[] => [
    {
      label: 'Give a role',
      icon: <UserPlusIcon aria-hidden="true" />,
      onSelect: () => {
        fromMenu(() => {
          setGranting({ email: p.email })
        })
      },
    },
    ...p.grants
      .filter((g) => !(g.role === 'admin' && p.user_id === me?.id))
      .map((g) => ({
        label: `Remove ${grantLabel(g)}`,
        icon: <UserMinusIcon aria-hidden="true" />,
        destructive: true,
        onSelect: () => {
          fromMenu(() => {
            setRemoving({ person: p, grant: g })
          })
        },
      })),
  ]

  return (
    <div className="grid min-w-0 grid-cols-[minmax(0,1fr)] gap-4">
      <PageHeader
        title="People and roles"
        description="Who manages events and who is a FaithTech admin. Everyone else takes part through their team. Every change here is recorded in the audit log."
        actions={
          <Button
            onClick={() => {
              setGranting({ email: '' })
            }}
          >
            <UserPlusIcon aria-hidden="true" />
            Give someone a role
          </Button>
        }
      />
      {people.isPending ? (
        <div className="grid gap-2" aria-busy="true" aria-label="Loading people">
          {[0, 1, 2, 3].map((i) => (
            <Skeleton key={i} className="h-12 w-full" />
          ))}
        </div>
      ) : people.isError ? (
        <Alert variant="destructive" role="alert">
          <AlertDescription>{messageFor(people.error)}</AlertDescription>
        </Alert>
      ) : (
        <>
          <DataTable
            data={people.data.people}
            columns={columns}
            getRowId={(p) => p.user_id}
            getRowLabel={name}
            label="People"
            rowActions={rowActions}
            toolbar={
              <div className="relative w-full sm:w-72">
                <SearchIcon
                  aria-hidden="true"
                  className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground"
                />
                <Input
                  type="search"
                  aria-label="Search by name or email"
                  placeholder="Search by name or email"
                  className="pl-9"
                  value={search}
                  onChange={(e) => {
                    setSearch(e.target.value)
                  }}
                />
              </div>
            }
            empty={
              deferred.trim() ? (
                <EmptyState
                  icon={<SearchIcon />}
                  title="Nobody matches"
                  description="Check the spelling, or give a role to that address: their account is made when you do."
                />
              ) : (
                <EmptyState
                  icon={<UsersIcon />}
                  title="Nobody has signed in yet"
                  description="Give someone a role by their email address. It becomes theirs when they first sign in."
                />
              )
            }
          />
          {people.data.truncated && (
            <p className="text-sm text-muted-foreground">
              Showing the first {people.data.people.length}. Search to find someone else.
            </p>
          )}
          <p className="flex max-w-prose items-start gap-2 text-sm text-muted-foreground">
            <ShieldCheckIcon aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
            &ldquo;Address not proven&rdquo;: an invite link set this account up and nobody has
            signed in to it by email yet. Giving it a role first removes its password, so only the
            owner of the address can use it.
          </p>
        </>
      )}

      <GrantDialog
        open={granting !== null}
        initialEmail={granting?.email ?? ''}
        onOpenChange={(open) => {
          if (open) return
          setGranting(null)
          restoreFocus()
        }}
      />
      <ConfirmDialog
        open={removing !== null}
        onOpenChange={(open) => {
          if (open) return
          setRemoving(null)
          restoreFocus()
        }}
        title={
          shownRemoving
            ? `Remove ${grantLabel(shownRemoving.grant)} from ${name(shownRemoving.person)}?`
            : ''
        }
        description={
          shownRemoving?.grant.role === 'admin'
            ? 'They lose the AI gateway, keys, every event and everyone’s roles at once.'
            : 'They stop seeing that event in the console straight away. You can give the role back at any time.'
        }
        confirmText={shownRemoving?.grant.role === 'admin' ? shownRemoving.person.email : undefined}
        confirmLabel="Remove role"
        pendingLabel="Removing…"
        destructive
        describeError={messageFor}
        onConfirm={async () => {
          if (!removing) return
          await revokeRole(client, removing.person, removing.grant)
          toast.success(`Removed ${grantLabel(removing.grant)} from ${name(removing.person)}`)
        }}
      />
    </div>
  )
}
