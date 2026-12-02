import { useQueryClient } from '@tanstack/react-query'
import { useState, type SyntheticEvent } from 'react'
import { Link, useNavigate, useParams } from 'react-router'

import { ApiError } from '../../app/auth/session'
import { cn } from '../../components/cn'
import { Alert, AlertDescription, AlertTitle } from '../../components/ui/alert'
import { Button } from '../../components/ui/button'
import { Checkbox } from '../../components/ui/checkbox'
import { ErrorState } from '../../components/ui/error-state'
import { FocusedLayout } from '../../components/ui/focused-layout'
import { FormField } from '../../components/ui/form-field'
import { Input } from '../../components/ui/input'
import { Skeleton } from '../../components/ui/skeleton'
import { focusRing } from '../../components/ui/styles'
import { DateBlock } from '../events/DateBlock'
import {
  errorMessage,
  MY_TEAMS_QUERY_KEY,
  OPEN_EVENTS_QUERY_KEY,
  registerTeam,
  teamQueryKey,
  useOpenEvents,
  type TeamPageState,
} from './api'
import { formatWhen } from './format'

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
    <Link
      to="/teams"
      className={cn('rounded-sm text-muted-foreground hover:text-foreground', focusRing)}
    >
      ‹ Your teams
    </Link>
  )
  if (events.isPending) {
    return (
      <FocusedLayout back={back}>
        <div className="grid gap-4" aria-busy="true">
          <p role="status" className="sr-only">
            Loading the event…
          </p>
          <Skeleton className="h-8 w-2/3" />
          <Skeleton className="h-20 rounded-lg" />
          <Skeleton className="h-40 rounded-lg" />
        </div>
      </FocusedLayout>
    )
  }
  const row = events.data?.find((r) => r.event.id === eventId)
  if (!row) {
    return (
      <FocusedLayout back={back}>
        <ErrorState
          title="Register a team"
          reason="This event isn't open for registration. It may have started already, or the link may be wrong."
          primaryAction={
            <Button asChild variant="outline">
              <Link to="/teams">Back to your teams</Link>
            </Button>
          }
          className="py-0 sm:py-0"
        />
      </FocusedLayout>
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
    <FocusedLayout
      back={back}
      eyebrow={event.name}
      title="Register a team"
      description="You'll be the team leader: you invite the others, and you can hand the role to someone else later."
    >
      <div className="flex items-center gap-3 rounded-lg border bg-card p-4">
        <DateBlock iso={event.starts_at} timeZone={event.timezone} size="sm" />
        <div className="grid min-w-0 gap-0.5 text-sm">
          <p className="font-medium">{event.name}</p>
          <p className="text-muted-foreground">
            Starts {formatWhen(event.starts_at, event.timezone)} ({event.timezone}) · up to{' '}
            {event.max_team_size} people per team
          </p>
        </div>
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
          description="Something your team will recognise, up to 80 characters."
          error={nameError}
        >
          <Input
            value={name}
            maxLength={NAME_MAX * 2}
            autoComplete="off"
            aria-required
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
        <section
          aria-labelledby="what-next"
          className="grid gap-2 rounded-lg bg-subtle p-4 text-sm"
        >
          <h2 id="what-next" className="font-medium">
            What happens next
          </h2>
          <ol className="grid list-decimal gap-1 pl-5 text-muted-foreground">
            <li>You get your team page, with a link to invite the people you'll build with.</li>
            <li>Everyone fills in a short intake: about 3 minutes each.</li>
            <li>An event manager approves the team before the event. We email you when they do.</li>
          </ol>
        </section>
        <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <Button asChild variant="ghost">
            <Link to="/teams">Cancel</Link>
          </Button>
          <Button type="submit" busy={pending}>
            {pending ? 'Registering…' : 'Register team'}
          </Button>
        </div>
      </form>
    </FocusedLayout>
  )
}
