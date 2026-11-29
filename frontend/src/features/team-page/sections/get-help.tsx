import { useQueryClient } from '@tanstack/react-query'
import { LifeBuoyIcon } from 'lucide-react'
import { useState, type SyntheticEvent } from 'react'

import { Alert, AlertDescription, AlertTitle } from '../../../components/ui/alert'
import { Badge } from '../../../components/ui/badge'
import { Button } from '../../../components/ui/button'
import { FormField } from '../../../components/ui/form-field'
import { Textarea } from '../../../components/ui/textarea'
import {
  askForHelp,
  errorMessage,
  formatWhen,
  MESSAGE_MAX,
  STATUS,
  statusSentence,
  useMyHelpRequests,
  type MyHelpRequest,
} from '../../help/api'
import { useTeam } from '../../teams/api'
import type { TeamPageSection, TeamPageSectionProps } from '../registry'

/**
 * **Get help** (E11.S2, TBX-04): a member asks the event's organizers for help. The server adds
 * the team's setup (hosting space, repository, app) to the request; `creator doctor --send`
 * adds the computer's check results. The member follows each request here.
 */
function GetHelp({ teamId }: TeamPageSectionProps) {
  const team = useTeam(teamId).data
  const mine = useMyHelpRequests(teamId, team !== undefined)
  const client = useQueryClient()
  const [open, setOpen] = useState(false)
  const [message, setMessage] = useState('')
  const [sending, setSending] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const [sent, setSent] = useState(false)
  if (!team) return null

  const timeZone = team.event.timezone
  const canAsk = mine.data?.can_ask ?? true
  const tooLong = message.length > MESSAGE_MAX

  const submit = async (event: SyntheticEvent) => {
    event.preventDefault()
    if (tooLong) return
    setSending(true)
    setProblem(null)
    try {
      await askForHelp(client, teamId, message)
      setMessage('')
      setOpen(false)
      setSent(true)
    } catch (error) {
      setProblem(errorMessage(error))
    } finally {
      setSending(false)
    }
  }

  return (
    <div className="space-y-4">
      <p>
        Stuck? Ask your event's organizers. They see your message and how your team's setup is doing
        (hosting space, repository and app), so you don't have to explain it all.
      </p>
      <p className="text-sm text-muted-foreground">
        Working in the terminal? Run{' '}
        <code className="font-mono whitespace-nowrap">creator doctor --send</code> to send your
        computer's check results with your request.
      </p>

      {sent && (
        <Alert variant="success" role="status">
          <AlertTitle>Sent. Your event's organizers have your request.</AlertTitle>
          <AlertDescription>You'll see here when someone picks it up.</AlertDescription>
        </Alert>
      )}

      {!canAsk ? (
        <p role="status" className="text-sm">
          You've sent several requests in a short time, and the organizers have them all. Find an
          organizer in the room if it's urgent.
        </p>
      ) : open ? (
        <form className="space-y-3" onSubmit={(e) => void submit(e)} noValidate>
          <FormField
            label="What's wrong? (optional)"
            description="Say what you were trying to do and what happened. Never paste a password or key."
            error={tooLong ? `Keep it under ${String(MESSAGE_MAX)} characters.` : undefined}
          >
            <Textarea
              value={message}
              rows={4}
              onChange={(e) => {
                setMessage(e.target.value)
              }}
            />
          </FormField>
          {problem && (
            <p role="alert" className="text-sm font-medium text-destructive">
              {problem}
            </p>
          )}
          <div className="flex flex-wrap gap-2">
            <Button type="submit" disabled={sending || tooLong}>
              {sending ? 'Sending…' : 'Send to the organizers'}
            </Button>
            <Button
              type="button"
              variant="outline"
              onClick={() => {
                setOpen(false)
                setProblem(null)
              }}
            >
              Cancel
            </Button>
          </div>
        </form>
      ) : (
        <Button
          onClick={() => {
            setOpen(true)
            setSent(false)
          }}
        >
          <LifeBuoyIcon aria-hidden="true" />
          Get help
        </Button>
      )}

      {mine.isError && (
        <p role="alert" className="text-sm font-medium text-destructive">
          We couldn't load your help requests. {errorMessage(mine.error)}
        </p>
      )}
      {mine.data && mine.data.requests.length > 0 && (
        <div className="space-y-2">
          <h3 className="font-semibold">Your requests</h3>
          <ul aria-label="Your help requests" className="space-y-3">
            {mine.data.requests.map((request) => (
              <RequestItem key={request.id} request={request} timeZone={timeZone} />
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}

function RequestItem({ request, timeZone }: { request: MyHelpRequest; timeZone: string }) {
  const status = STATUS[request.status]
  return (
    <li className="space-y-2 rounded-md border p-3 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <Badge variant={status.variant}>{status.label}</Badge>
        <span className="text-muted-foreground">
          Sent {formatWhen(request.created_at, timeZone)}
          {request.source === 'creator' ? ' from Creator, with your check results' : ''}
        </span>
      </div>
      <p aria-live="polite">{statusSentence(request)}</p>
      {request.message && (
        <p className="break-words whitespace-pre-line text-muted-foreground">
          <span className="font-medium text-foreground">You wrote: </span>
          {request.message}
        </p>
      )}
      {request.redactions > 0 && (
        <p className="text-muted-foreground">
          Something that looked like a password or key was removed before it was kept.
        </p>
      )}
      {request.note && (
        <div className="rounded-md bg-muted p-2">
          <p className="font-medium">
            A note from {request.handled_by?.display_name ?? 'the organizers'}:
          </p>
          <p className="break-words whitespace-pre-line">{request.note}</p>
        </div>
      )}
    </li>
  )
}

export const section: TeamPageSection = {
  id: 'get-help',
  title: 'Get help',
  linkLabel: 'Go to Get help',
  order: 10,
  group: 'help',
  Component: GetHelp,
  visible: (team) => team.my_role !== 'viewer' && team.status !== 'withdrawn',
}
