import { useQuery, useQueryClient } from '@tanstack/react-query'
import { MailQuestionIcon } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router'

import { signInPath } from '../../app/auth/paths'
import { ApiError, useSession } from '../../app/auth/session'
import { Alert, AlertDescription, AlertTitle } from '../../components/ui/alert'
import { Button } from '../../components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '../../components/ui/card'
import { EmptyState } from '../../components/ui/empty-state'
import {
  acceptInvite,
  errorMessage,
  MY_TEAMS_QUERY_KEY,
  OPEN_EVENTS_QUERY_KEY,
  previewInvite,
  type InvitePreview,
  type TeamPageState,
} from './api'
import { formatWhen, linkClass } from './format'
import {
  clearPendingInvite,
  FINAL_INVITE_ERRORS,
  readPendingInvite,
  savePendingInvite,
} from './pendingInvite'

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
      <section className="space-y-6">
        <h1 className="text-2xl">Join a team</h1>
        <EmptyState
          headingLevel={2}
          icon={<MailQuestionIcon />}
          title="Open the link from your invite"
          description="To join a team, open the invite email your team leader sent, or the join link they shared with you."
          action={
            <Link to="/teams" className={linkClass}>
              Go to your teams
            </Link>
          }
        />
      </section>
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

  return (
    <section className="max-w-2xl space-y-6">
      {preview.isPending && (
        <>
          <h1 className="text-2xl">Join a team</h1>
          <p role="status" className="text-muted-foreground">
            Opening your invite…
          </p>
        </>
      )}
      {preview.isError && (
        <>
          <h1 className="text-2xl">This invite doesn't work</h1>
          <Alert variant="destructive" role="alert">
            <AlertTitle>{errorMessage(preview.error)}</AlertTitle>
          </Alert>
          <div className="flex flex-wrap gap-4">
            <Button variant="outline" onClick={dismiss}>
              Forget this invite
            </Button>
            <Link to="/teams" className={linkClass}>
              Go to your teams
            </Link>
          </div>
        </>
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
    </section>
  )
}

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
  return (
    <>
      <h1 className="text-2xl">Join {invite.team_name}</h1>
      <Card>
        <CardHeader>
          <CardTitle className="text-xl">{event.name}</CardTitle>
          <CardDescription>
            Starts {formatWhen(event.starts_at, event.timezone)} ({event.timezone})
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          <p>
            {invite.leader_name
              ? `${invite.leader_name} leads this team for ${event.name}.`
              : `This team is building at ${event.name}.`}
          </p>
          <p>
            {invite.members} of {event.max_team_size} places taken.
          </p>
          {invite.sent_to && (
            <p className="text-sm text-muted-foreground">
              This invite was sent to {invite.sent_to}. Sign in with that address to accept it.
            </p>
          )}
        </CardContent>
      </Card>
      {invite.full && (
        <Alert variant="warning">
          <AlertTitle>This team is full right now.</AlertTitle>
          <AlertDescription>
            <p>Ask the team leader to make room, then open this page again.</p>
          </AlertDescription>
        </Alert>
      )}
      {problem && (
        <Alert variant="destructive" role="alert">
          <AlertTitle>We couldn't add you to the team.</AlertTitle>
          <AlertDescription>
            <p>{problem}</p>
          </AlertDescription>
        </Alert>
      )}
      <div className="flex flex-wrap items-center gap-4">
        {checking ? (
          <p role="status" className="text-muted-foreground">
            Checking that you're signed in…
          </p>
        ) : signedIn ? (
          <Button onClick={onJoin} busy={pending} disabled={invite.full}>
            {pending ? 'Joining…' : 'Join team'}
          </Button>
        ) : (
          <>
            <Button onClick={onSignIn}>Sign in to join</Button>
            <p className="text-sm text-muted-foreground">
              We'll bring you back here after you sign in.
            </p>
          </>
        )}
        <Button variant="ghost" onClick={onDismiss}>
          Not now
        </Button>
      </div>
    </>
  )
}
