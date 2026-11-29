import { useQueryClient } from '@tanstack/react-query'
import { useState, type SyntheticEvent } from 'react'
import { Link, useNavigate, useParams } from 'react-router'

import { ApiError } from '../../app/auth/session'
import { Alert, AlertDescription, AlertTitle } from '../../components/ui/alert'
import { Button } from '../../components/ui/button'
import { Checkbox } from '../../components/ui/checkbox'
import { FormField } from '../../components/ui/form-field'
import { Input } from '../../components/ui/input'
import {
  errorMessage,
  MY_TEAMS_QUERY_KEY,
  OPEN_EVENTS_QUERY_KEY,
  registerTeam,
  teamQueryKey,
  useOpenEvents,
  type TeamPageState,
} from './api'
import { formatWhen, linkClass } from './format'

const NAME_MAX = 80

/** /teams/register/:eventId: name your team; you become its leader. */
export function RegisterTeamPage() {
  const { eventId = '' } = useParams()
  const events = useOpenEvents()
  const client = useQueryClient()
  const navigate = useNavigate()
  const [name, setName] = useState('')
  const [isBuilder, setIsBuilder] = useState(false)
  const [nameError, setNameError] = useState<string | undefined>()
  const [problem, setProblem] = useState<string | null>(null)
  const [pending, setPending] = useState(false)

  const back = (
    <Link to="/teams" className={linkClass}>
      Back to your teams
    </Link>
  )
  if (events.isPending) {
    return (
      <p role="status" className="text-muted-foreground">
        Loading the event…
      </p>
    )
  }
  const row = events.data?.find((r) => r.event.id === eventId)
  if (!row) {
    return (
      <section className="space-y-3">
        <h1 className="text-2xl">Register a team</h1>
        <p>
          This event isn't open for registration. It may have started already, or the link may be
          wrong.
        </p>
        <p>{back}</p>
      </section>
    )
  }
  const { event } = row

  const submit = async (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault()
    const clean = name.trim()
    if (!clean) {
      setNameError('Add a name for your team, like “Lamplight”.')
      return
    }
    if (clean.length > NAME_MAX) {
      setNameError(`Use ${String(NAME_MAX)} characters or fewer for the name.`)
      return
    }
    setNameError(undefined)
    setProblem(null)
    setPending(true)
    try {
      const team = await registerTeam(client, {
        event_id: event.id,
        name: clean,
        is_builder: isBuilder,
      })
      client.setQueryData(teamQueryKey(team.id), team)
      void client.invalidateQueries({ queryKey: MY_TEAMS_QUERY_KEY })
      void client.invalidateQueries({ queryKey: OPEN_EVENTS_QUERY_KEY })
      void navigate(`/teams/${team.id}`, {
        state: { notice: 'registered' } satisfies TeamPageState,
      })
    } catch (error) {
      if (error instanceof ApiError && error.code === 'invalid_team_name') {
        setNameError(error.message)
      } else {
        setProblem(errorMessage(error))
      }
    } finally {
      setPending(false)
    }
  }

  return (
    <section className="max-w-2xl space-y-6">
      <p>{back}</p>
      <div className="space-y-2">
        <h1 className="text-2xl">Register a team for {event.name}</h1>
        <p className="text-muted-foreground">
          Starts {formatWhen(event.starts_at, event.timezone)} ({event.timezone}). You'll be the
          team leader: you invite the others, and you can hand the role to someone else later. Teams
          can have up to {event.max_team_size} people.
        </p>
      </div>
      {problem && (
        <Alert variant="destructive" role="alert">
          <AlertTitle>We couldn't register your team.</AlertTitle>
          <AlertDescription>
            <p>{problem}</p>
          </AlertDescription>
        </Alert>
      )}
      <form className="grid gap-6" noValidate onSubmit={(e) => void submit(e)}>
        <FormField
          label="Team name"
          required
          description="Something your team will recognise. You can't use more than 80 characters."
          error={nameError}
        >
          <Input
            value={name}
            maxLength={NAME_MAX * 2}
            autoComplete="off"
            onChange={(e) => {
              setName(e.target.value)
            }}
          />
        </FormField>
        <FormField
          layout="inline"
          label="I'll build with Claude Code too"
          description="Builders use Claude Code on their own laptop. Participants use the team page, Miro and design inspiration. You can change this later."
        >
          <Checkbox
            checked={isBuilder}
            onCheckedChange={(v) => {
              setIsBuilder(v === true)
            }}
          />
        </FormField>
        <div className="flex flex-wrap items-center gap-4">
          <Button type="submit" disabled={pending}>
            {pending ? 'Registering…' : 'Register team'}
          </Button>
          <Link to="/teams" className={linkClass}>
            Cancel
          </Link>
        </div>
      </form>
    </section>
  )
}
