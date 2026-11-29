import { useState, type SyntheticEvent } from 'react'

import { ApiError } from '../../../app/auth/session'
import { Alert, AlertTitle } from '../../../components/ui/alert'
import { Button } from '../../../components/ui/button'
import { FormField } from '../../../components/ui/form-field'
import { Input } from '../../../components/ui/input'
import {
  cancelInvite,
  errorMessage,
  freshJoinLinkQueryKey,
  invitesQueryKey,
  makeJoinLink,
  sendInvite,
  turnOffJoinLink,
  useFreshJoinLink,
  useInvites,
  useTeam,
  type FreshJoinLink,
  type Invites,
  type JoinLink,
  type Team,
} from '../../teams/api'
import { ConfirmDialog } from '../../teams/ConfirmDialog'
import { formatWhen } from '../../teams/format'
import { useTeamUpdate } from '../../teams/useTeamUpdate'
import type { TeamPageSection, TeamPageSectionProps } from '../registry'

/** The leader invites people by email or with a join link (REG-02). */
function Invite({ teamId }: TeamPageSectionProps) {
  const team = useTeam(teamId).data
  const invites = useInvites(teamId, Boolean(team?.permissions.manage))
  if (!team) return null
  const full = team.members.length >= team.event.max_team_size
  return (
    <div className="space-y-6">
      <p className="text-muted-foreground">
        Your team has {team.members.length} of {team.event.max_team_size} places filled.
        {full
          ? ' It’s full: people can’t join until someone leaves.'
          : ' People join with their own PathCreators account.'}
      </p>
      {!team.permissions.changes_open ? (
        <p>The event has started, so you can't invite anyone new.</p>
      ) : (
        <>
          <EmailInvite team={team} disabled={full} />
          {invites.isError && (
            <p role="alert" className="text-sm font-medium text-destructive">
              We couldn't load your invites. {errorMessage(invites.error)}
            </p>
          )}
          {invites.data && <OpenInvites team={team} invites={invites.data} />}
          {invites.data && <JoinLinkBlock team={team} link={invites.data.join_link} />}
        </>
      )}
    </div>
  )
}

function EmailInvite({ team, disabled }: { team: Team; disabled: boolean }) {
  const { client, refresh } = useTeamUpdate(team.id)
  const [email, setEmail] = useState('')
  const [error, setError] = useState<string | undefined>()
  const [sent, setSent] = useState<string | null>(null)
  const [pending, setPending] = useState(false)

  const submit = async (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault()
    setSent(null)
    if (!email.trim()) {
      setError('Add the email address of the person you want to invite.')
      return
    }
    setError(undefined)
    setPending(true)
    try {
      const invite = await sendInvite(client, team.id, email.trim())
      setSent(invite.email)
      setEmail('')
      refresh()
    } catch (problem) {
      setError(
        problem instanceof ApiError && problem.code === 'invalid_email'
          ? problem.message
          : errorMessage(problem),
      )
    } finally {
      setPending(false)
    }
  }

  return (
    <form className="grid max-w-xl gap-3" noValidate onSubmit={(e) => void submit(e)}>
      <h3 className="font-semibold">Invite by email</h3>
      <FormField
        label="Email address"
        description="We'll email them a link to join. It works once, for that address."
        error={error}
      >
        <Input
          type="email"
          autoComplete="off"
          value={email}
          onChange={(e) => {
            setEmail(e.target.value)
          }}
        />
      </FormField>
      <div>
        <Button type="submit" disabled={pending || disabled}>
          {pending ? 'Sending…' : 'Send invite'}
        </Button>
      </div>
      {sent && (
        <Alert variant="success">
          <AlertTitle>Invite sent to {sent}.</AlertTitle>
        </Alert>
      )}
    </form>
  )
}

function OpenInvites({ team, invites }: { team: Team; invites: Invites }) {
  const { client } = useTeamUpdate(team.id)
  const [problem, setProblem] = useState<string | null>(null)
  if (invites.invites.length === 0) return null
  const cancel = async (id: string) => {
    setProblem(null)
    try {
      client.setQueryData(invitesQueryKey(team.id), await cancelInvite(client, team.id, id))
    } catch (error) {
      setProblem(errorMessage(error))
    }
  }
  return (
    <div className="space-y-3">
      <h3 className="font-semibold">Waiting to join</h3>
      {problem && (
        <p role="alert" className="text-sm font-medium text-destructive">
          {problem}
        </p>
      )}
      <ul className="grid gap-2" aria-label="Open invites">
        {invites.invites.map((invite) => (
          <li
            key={invite.id}
            className="flex flex-wrap items-center justify-between gap-2 rounded-lg border p-3"
          >
            <span>
              {invite.email}
              <span className="block text-sm text-muted-foreground">
                Invite works until {formatWhen(invite.expires_at, team.event.timezone)}
              </span>
            </span>
            <Button
              variant="outline"
              size="sm"
              aria-label={`Cancel invite for ${invite.email}`}
              onClick={() => void cancel(invite.id)}
            >
              Cancel invite
            </Button>
          </li>
        ))}
      </ul>
    </div>
  )
}

function JoinLinkBlock({ team, link }: { team: Team; link: JoinLink | null }) {
  const { client } = useTeamUpdate(team.id)
  const fresh = useFreshJoinLink(team.id).data ?? null
  const setFresh = (value: FreshJoinLink | null) => {
    client.setQueryData(freshJoinLinkQueryKey(team.id), value)
  }
  const [copied, setCopied] = useState<string | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const tz = team.event.timezone
  const shown = fresh && link && fresh.link.id === link.id ? fresh.link : null

  const make = async () => {
    setPending(true)
    setProblem(null)
    setCopied(null)
    try {
      const made = await makeJoinLink(client, team.id)
      setFresh({ link: made, reason: 'made' })
      client.setQueryData<Invites>(invitesQueryKey(team.id), (old) =>
        old ? { ...old, join_link: { ...made, url: null } } : old,
      )
    } catch (error) {
      setProblem(errorMessage(error))
    } finally {
      setPending(false)
    }
  }

  const copy = async (url: string) => {
    try {
      await navigator.clipboard.writeText(url)
      setCopied('Link copied. Paste it into a message to your team.')
    } catch {
      setCopied('We couldn’t copy it for you. Select the link above and copy it yourself.')
    }
  }

  return (
    <div className="max-w-xl space-y-3">
      <h3 className="font-semibold">Share a join link</h3>
      <p className="text-muted-foreground">
        Anyone with the link can join your team after signing in, while there's room. Share it only
        with your team.
      </p>
      {problem && (
        <p role="alert" className="text-sm font-medium text-destructive">
          {problem}
        </p>
      )}
      {!link && (
        <Button onClick={() => void make()} disabled={pending}>
          {pending ? 'Making the link…' : 'Make a join link'}
        </Button>
      )}
      {shown?.url && (
        <div className="space-y-2">
          {fresh?.reason === 'member_removed' && (
            <p role="status" data-testid="join-link-replaced">
              Your old join link stopped working when you removed someone, so they can't use it to
              come back. Here's a new one to share with anyone still to join.
            </p>
          )}
          <FormField
            label="Your team's join link"
            description={`Works until ${formatWhen(shown.expires_at, tz)}. We only show it now, so copy it.`}
          >
            <Input
              readOnly
              value={shown.url}
              data-testid="join-link-url"
              onFocus={(e) => {
                e.currentTarget.select()
              }}
            />
          </FormField>
          <Button variant="outline" size="sm" onClick={() => void copy(shown.url ?? '')}>
            Copy link
          </Button>
          {copied && (
            <p role="status" className="text-sm">
              {copied}
            </p>
          )}
        </div>
      )}
      {link && !shown && (
        <p>
          {link.expired
            ? 'Your join link has expired. Make a new one to share.'
            : `Your join link works until ${formatWhen(link.expires_at, tz)}. We only show it once, when it's made. Make a new link to share it again (the old one stops working).`}
        </p>
      )}
      {link && (
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" size="sm" onClick={() => void make()} disabled={pending}>
            {pending ? 'Making the link…' : 'Make a new link'}
          </Button>
          <ConfirmDialog
            trigger="Turn off the link"
            title="Turn off your join link?"
            description="Nobody new can join with it. People already on the team stay."
            confirmLabel="Turn off the link"
            pendingLabel="Turning off…"
            destructive
            onConfirm={async () => {
              setFresh(null)
              client.setQueryData(invitesQueryKey(team.id), await turnOffJoinLink(client, team.id))
            }}
          />
        </div>
      )}
    </div>
  )
}

export const section: TeamPageSection = {
  id: 'invite',
  title: 'Invite people',
  linkLabel: 'Go to Invite people',
  order: 20,
  group: 'team',
  Component: Invite,
  visible: (team) => team.permissions.manage,
}
