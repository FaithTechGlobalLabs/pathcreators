import { useQuery, useQueryClient } from '@tanstack/react-query'
import { MailQuestionIcon } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router'

import { signInPath } from '../../app/auth/paths'
import { ApiError, useSession } from '../../app/auth/session'
import { Alert, AlertDescription, AlertTitle } from '../../components/ui/alert'
import { Avatar, AvatarGroup } from '../../components/ui/avatar'
import { Button } from '../../components/ui/button'
import { EmptyState } from '../../components/ui/empty-state'
import { ErrorState } from '../../components/ui/error-state'
import { FocusedLayout } from '../../components/ui/focused-layout'
import { Skeleton } from '../../components/ui/skeleton'
import { DateBlock } from '../events/DateBlock'
import { InviteLinkForm } from '../home/InviteLinkForm'
import {
  acceptInvite,
  errorMessage,
  MY_TEAMS_QUERY_KEY,
  OPEN_EVENTS_QUERY_KEY,
  previewInvite,
  type InvitePreview,
  type TeamPageState,
} from './api'
import { formatWhen } from './format'
import {
  clearPendingInvite,
  FINAL_INVITE_ERRORS,
  readPendingInvite,
  savePendingInvite,
} from './pendingInvite'
import { TeamStatusBadge } from './TeamStatusBadge'

function tokenFromHash(hash: string): string | null {
  const token = new URLSearchParams(hash.replace(/^#/, '')).get('token')
  return token && /^[A-Za-z0-9_-]{16,128}$/.test(token) ? token : null
}

function isFinal(error: unknown): boolean {
  return error instanceof ApiError && FINAL_INVITE_ERRORS.has(error.code)
}

/** /join#token=…: see what an invite or join link is for, sign in if needed, and join. */
export function JoinPage() {
  const location = useLocation()
  const navigate = useNavigate()
  const client = useQueryClient()
  const session = useSession()
  const fromHash = tokenFromHash(location.hash)
  const [token, setToken] = useState<string | null>(() => fromHash ?? readPendingInvite())
  const [problem, setProblem] = useState<string | null>(null)
  const [pending, setPending] = useState(false)

  // A link pasted on this page (#10) arrives while it is already open: use it.
  if (fromHash && fromHash !== token) setToken(fromHash)

  // Keep the token, then take it out of the address bar and the browser history.
  useEffect(() => {
    if (fromHash) {
      savePendingInvite(fromHash)
      void navigate('/join', { replace: true })
    }
  }, [fromHash, navigate])

  const preview = useQuery({
    queryKey: ['teams', 'invite-preview', token],
    queryFn: () => previewInvite(client, token ?? ''),
    enabled: token !== null,
    retry: false,
    staleTime: 30_000,
  })

  // Once we know when the invite expires, keep it no longer than that. If it can never work
  // (expired, used, registration closed...), forget it.
  useEffect(() => {
    if (token && preview.data) {
      savePendingInvite(token, { expiresAt: preview.data.expires_at, onlyIfKept: true })
    }
  }, [token, preview.data])
  useEffect(() => {
    if (isFinal(preview.error)) clearPendingInvite()
  }, [preview.error])

  if (token === null) {
    return (
      <FocusedLayout title="Join a team">
        <EmptyState
          headingLevel={2}
          icon={<MailQuestionIcon />}
          title="Open the link from your invite"
          description="To join a team, open the invite email your team leader sent, or the join link they shared with you. Or paste the link below."
          action={
            <Button asChild variant="outline">
              <Link to="/teams">Go to your teams</Link>
            </Button>
          }
        />
        <InviteLinkForm />
      </FocusedLayout>
    )
  }

  const dismiss = () => {
    clearPendingInvite()
    setToken(null)
  }

  const join = async () => {
    setPending(true)
    setProblem(null)
    try {
      const result = await acceptInvite(client, token)
      clearPendingInvite()
      void client.invalidateQueries({ queryKey: MY_TEAMS_QUERY_KEY })
      void client.invalidateQueries({ queryKey: OPEN_EVENTS_QUERY_KEY })
      void navigate(`/teams/${result.team_id}`, {
        state: { notice: 'joined' } satisfies TeamPageState,
      })
    } catch (error) {
      if (isFinal(error)) clearPendingInvite()
      setProblem(errorMessage(error))
    } finally {
      setPending(false)
    }
  }

  if (preview.isError) {
    return (
      <FocusedLayout>
        <ErrorState
          title="This invite doesn't work"
          reason={errorMessage(preview.error)}
          primaryAction={
            <Button asChild>
              <Link to="/teams">Go to your teams</Link>
            </Button>
          }
          secondaryAction={
            <Button variant="outline" onClick={dismiss}>
              Forget this invite
            </Button>
          }
          className="py-0 sm:py-0"
        />
        <p className="text-sm text-muted-foreground">
          Ask your team leader for a new link, or to invite the email address you sign in with.
        </p>
      </FocusedLayout>
    )
  }

  return (
    <FocusedLayout>
      {preview.isPending && (
        <div className="grid gap-4 rounded-xl border p-card" aria-busy="true">
          <h1 className="sr-only">Join a team</h1>
          <p role="status" className="sr-only">
            Opening your invite…
          </p>
          <Skeleton className="size-12 rounded-full" />
          <Skeleton className="h-8 w-2/3" />
          <Skeleton className="h-4 w-full" />
          <Skeleton className="h-11 w-full" />
        </div>
      )}
      {preview.data && (
        <InviteCard
          invite={preview.data}
          signedIn={session.data?.authenticated === true}
          checking={session.isPending}
          pending={pending}
          problem={problem}
          onSignIn={() => void navigate(signInPath('/join'))}
          onJoin={() => void join()}
          onDismiss={dismiss}
        />
      )}
    </FocusedLayout>
  )
}

/** The invite, Slack-style: the team, its event and its people, then one clear action. */
function InviteCard({
  invite,
  signedIn,
  checking,
  pending,
  problem,
  onSignIn,
  onJoin,
  onDismiss,
}: {
  invite: InvitePreview
  signedIn: boolean
  checking: boolean
  pending: boolean
  problem: string | null
  onSignIn: () => void
  onJoin: () => void
  onDismiss: () => void
}) {
  const { event } = invite
  const status = invite.team_status
  // Initials only: someone not yet on the team doesn't see members' names or photos. The
  // leader is named on the invite already, so the faces are read as "Lina Haddad and 2 others".
  const people = invite.member_avatars.map((f) => ({
    name: f.is_leader && invite.leader_name ? invite.leader_name : f.initials,
  }))
  const others = invite.member_avatars.filter((f) => !f.is_leader).length
  const facesLabel = invite.leader_name
    ? others > 0
      ? `${invite.leader_name} and ${String(others)} ${others === 1 ? 'other' : 'others'}`
      : invite.leader_name
    : `${String(people.length)} ${people.length === 1 ? 'member' : 'members'}`
  return (
    <section
      aria-labelledby="invite-title"
      className="grid gap-6 rounded-xl border border-border-strong bg-surface-raised p-card shadow-e1"
    >
      <div className="grid justify-items-start gap-3">
        <Avatar name={invite.team_name} size="lg" className="rounded-lg" />
        <div className="grid gap-1">
          <p className="text-sm text-muted-foreground">
            {invite.leader_name
              ? `${invite.leader_name} leads this team for ${event.name}.`
              : `This team is building at ${event.name}.`}
          </p>
          <h1 id="invite-title" className="type-h1">
            Join {invite.team_name}
          </h1>
        </div>
      </div>

      <div className="grid gap-3 rounded-lg border bg-card p-4">
        <div className="flex items-center gap-3">
          <DateBlock iso={event.starts_at} timeZone={event.timezone} size="sm" />
          <div className="grid min-w-0 gap-0.5">
            <h2 className="font-medium">{event.name}</h2>
            <p className="text-sm text-muted-foreground">
              Starts {formatWhen(event.starts_at, event.timezone)} ({event.timezone})
            </p>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-3 border-t pt-3">
          {people.length > 0 && (
            <AvatarGroup people={people} size="sm" max={6} label={facesLabel} />
          )}
          <p className="text-sm">
            {invite.members} of {event.max_team_size} places taken.
          </p>
          {status !== 'approved' && <TeamStatusBadge status={status} />}
        </div>
      </div>

      {invite.sent_to && (
        <p className="text-sm text-muted-foreground">
          This invite was sent to {invite.sent_to}. Sign in with that address to accept it.
        </p>
      )}
      {invite.full && (
        <p className="rounded-lg border border-warning-border bg-warning-subtle px-4 py-3 text-sm text-warning-subtle-foreground">
          <span className="font-medium">This team is full right now.</span> Ask the team leader to
          make room, then open this page again.
        </p>
      )}
      {problem && (
        <Alert variant="destructive" role="alert">
          <AlertTitle>We couldn't add you to the team.</AlertTitle>
          <AlertDescription>
            <p>{problem}</p>
          </AlertDescription>
        </Alert>
      )}
      <div className="grid gap-2">
        {checking ? (
          <>
            <p role="status" className="sr-only">
              Checking that you're signed in…
            </p>
            <Skeleton className="h-11 w-full" />
          </>
        ) : signedIn ? (
          <Button
            size="lg"
            className="w-full"
            onClick={onJoin}
            busy={pending}
            disabled={invite.full}
          >
            {pending ? 'Joining…' : 'Join team'}
          </Button>
        ) : (
          <>
            <Button size="lg" className="w-full" onClick={onSignIn}>
              Sign in to join
            </Button>
            <p className="text-center text-sm text-muted-foreground">
              We'll bring you back here after you sign in.
            </p>
          </>
        )}
        <Button variant="ghost" className="w-full" onClick={onDismiss}>
          Not now
        </Button>
      </div>
    </section>
  )
}
