import { LinkIcon, MailIcon, UserPlusIcon } from 'lucide-react'
import { useState, type SyntheticEvent } from 'react'

import { ApiError } from '../../../app/auth/session'
import { Alert } from '../../../components/ui/alert'
import { Button } from '../../../components/ui/button'
import { ConfirmButton } from '../../../components/ui/confirm-dialog'
import { CopyField } from '../../../components/ui/copy-button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '../../../components/ui/dialog'
import { FormField } from '../../../components/ui/form-field'
import { Input } from '../../../components/ui/input'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '../../../components/ui/tabs'
import { toast } from '../../../components/ui/toast'
import {
  errorMessage,
  freshJoinLinkQueryKey,
  invitesQueryKey,
  makeJoinLink,
  sendInvite,
  turnOffJoinLink,
  useFreshJoinLink,
  type FreshJoinLink,
  type Invites,
  type JoinLink,
  type Team,
} from '../../teams/api'
import { formatWhen } from '../../teams/format'
import { useTeamUpdate } from '../../teams/useTeamUpdate'

/**
 * "Invite teammate" (REG-02, audit E-13): a button in the Team tab's header opening a dialog
 * with two ways in: an email invite, or the team's join link to copy. The join link's address
 * is only shown when it is made (the API never sends it again).
 */
export function InviteDialog({ team, invites }: { team: Team; invites: Invites | undefined }) {
  const [tab, setTab] = useState<'email' | 'link'>('email')
  const full = team.members.length >= team.event.max_team_size
  return (
    <Dialog>
      <DialogTrigger asChild>
        <Button className="max-sm:h-11">
          <UserPlusIcon aria-hidden="true" />
          Invite teammate
        </Button>
      </DialogTrigger>
      <DialogContent size="default">
        <DialogHeader>
          <DialogTitle>Invite a teammate</DialogTitle>
          <DialogDescription>
            Your team has {team.members.length} of {team.event.max_team_size} places filled.
            {full
              ? ' It’s full: people can’t join until someone leaves.'
              : ' People join with their own PathCreators account.'}
          </DialogDescription>
        </DialogHeader>
        <Tabs
          variant="segmented"
          value={tab}
          onValueChange={(v) => {
            setTab(v === 'link' ? 'link' : 'email')
          }}
        >
          <TabsList aria-label="How to invite">
            <TabsTrigger value="email">
              <MailIcon aria-hidden="true" />
              By email
            </TabsTrigger>
            <TabsTrigger value="link">
              <LinkIcon aria-hidden="true" />
              With a link
            </TabsTrigger>
          </TabsList>
          <TabsContent value="email">
            <EmailInvite team={team} disabled={full} />
          </TabsContent>
          <TabsContent value="link">
            {invites ? (
              <JoinLinkBlock team={team} link={invites.join_link} />
            ) : (
              <p className="text-sm text-muted-foreground">Your join link shows here.</p>
            )}
          </TabsContent>
        </Tabs>
      </DialogContent>
    </Dialog>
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
      toast.success(`Invite sent to ${invite.email}`)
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
    <form className="grid gap-3" noValidate onSubmit={(e) => void submit(e)}>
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
      {sent && (
        <Alert variant="success" icon title={`Invite sent to ${sent}.`}>
          <p className="col-start-2 text-muted-foreground">
            They show as Pending in your team until they join.
          </p>
        </Alert>
      )}
      <div className="flex justify-end">
        <Button type="submit" busy={pending} disabled={disabled} className="max-sm:w-full">
          {pending ? 'Sending…' : 'Send invite'}
        </Button>
      </div>
    </form>
  )
}

function JoinLinkBlock({ team, link }: { team: Team; link: JoinLink | null }) {
  const { client } = useTeamUpdate(team.id)
  const fresh = useFreshJoinLink(team.id).data ?? null
  const setFresh = (value: FreshJoinLink | null) => {
    client.setQueryData(freshJoinLinkQueryKey(team.id), value)
  }
  const [problem, setProblem] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const tz = team.event.timezone
  const shown = fresh && link && fresh.link.id === link.id ? fresh.link : null

  const make = async () => {
    setPending(true)
    setProblem(null)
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

  return (
    <div className="grid gap-3">
      <p className="text-sm text-muted-foreground">
        Anyone with the link can join your team after signing in, while there's room. Share it only
        with your team.
      </p>
      {problem && (
        <p role="alert" className="text-sm font-medium text-destructive-subtle-foreground">
          {problem}
        </p>
      )}
      {!link && (
        <div>
          <Button onClick={() => void make()} busy={pending}>
            {pending ? 'Making the link…' : 'Make a join link'}
          </Button>
        </div>
      )}
      {shown?.url && <JoinLinkField url={shown.url} expiresAt={shown.expires_at} timeZone={tz} />}
      {link && !shown && (
        <p>
          {link.expired
            ? 'Your join link has expired. Make a new one to share.'
            : `Your join link works until ${formatWhen(link.expires_at, tz)}. We only show it once, when it's made. Make a new link to share it again (the old one stops working).`}
        </p>
      )}
      {link && (
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" size="sm" onClick={() => void make()} busy={pending}>
            {pending ? 'Making the link…' : 'Make a new link'}
          </Button>
          <ConfirmButton
            label="Turn off the link"
            accessibleLabel="Turn off the link"
            title="Turn off your join link?"
            description="Nobody new can join with it. People already on the team stay."
            confirmLabel="Turn off the link"
            pendingLabel="Turning off…"
            destructive
            describeError={errorMessage}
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

/** The join link, shown once: copy it now. */
export function JoinLinkField({
  url,
  expiresAt,
  timeZone,
}: {
  url: string
  expiresAt: string
  timeZone: string
}) {
  return (
    <div className="grid gap-1.5">
      <p className="text-sm font-medium">Your team's join link</p>
      <CopyField
        value={url}
        label="Your team's join link"
        copyLabel="Copy link"
        copiedMessage="Link copied. Paste it into a message to your team."
        mono
      />
      <p className="text-sm text-muted-foreground">
        Works until {formatWhen(expiresAt, timeZone)}. We only show it now, so copy it.
      </p>
    </div>
  )
}
