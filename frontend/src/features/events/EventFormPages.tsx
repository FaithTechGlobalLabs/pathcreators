import { useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'

import { useCurrentUser } from '../../app/auth/session'
import { Alert, AlertDescription, AlertTitle } from '../../components/ui/alert'
import {
  createEvent,
  errorMessage,
  eventQueryKey,
  EVENTS_QUERY_KEY,
  fieldProblems,
  updateEvent,
  useEvent,
  useEventDefaults,
  type EventItem,
} from './api'
import { EventForm, type DirtyFields, type FieldProblems } from './EventForm'
import type { SavedState } from './EventPage'
import {
  formFieldOf,
  formValuesOf,
  newEventDefaults,
  toEventChanges,
  toEventInput,
  type EventFormField,
  type EventFormValues,
} from './form'
import { canCreateEvents, isAdmin, linkClass } from './helpers'

function useSaved() {
  const client = useQueryClient()
  const navigate = useNavigate()
  return (event: EventItem, saved: SavedState['saved']) => {
    client.setQueryData(eventQueryKey(event.id), event)
    void client.invalidateQueries({ queryKey: EVENTS_QUERY_KEY, exact: true })
    void navigate(`/events/${event.id}`, { state: { saved } satisfies SavedState })
  }
}

/** Save, and on failure keep the API's words: a summary on top, the rest by field. */
function useSave() {
  const [problem, setProblem] = useState<string | null>(null)
  const run = async (save: () => Promise<void>): Promise<FieldProblems | undefined> => {
    setProblem(null)
    try {
      await save()
      return undefined
    } catch (error) {
      setProblem(errorMessage(error))
      return fieldProblems(error)
    }
  }
  return { problem, run }
}

/** /events/new */
export function NewEventPage() {
  const client = useQueryClient()
  const user = useCurrentUser()
  const defaults = useEventDefaults()
  const onSaved = useSaved()
  const { problem, run } = useSave()

  if (!canCreateEvents(user)) {
    return (
      <section className="space-y-2">
        <h1 className="text-2xl">Create an event</h1>
        <p>
          Only FaithTech admins and event managers for every event can create events. Ask a
          FaithTech admin if you need one.
        </p>
        <p>
          <Link to="/events" className={linkClass}>
            Back to events
          </Link>
        </p>
      </section>
    )
  }
  if (defaults.isPending) {
    return (
      <p role="status" className="text-muted-foreground">
        Getting the form ready…
      </p>
    )
  }

  const submit = (values: EventFormValues) =>
    run(async () => {
      onSaved(await createEvent(client, toEventInput(values)), 'created')
    })

  return (
    <section className="max-w-3xl space-y-6">
      <h1 className="text-2xl">Create an event</h1>
      <p className="text-muted-foreground">
        Set the dates, when AI access opens and closes, and how many teams can join. You can change
        all of it until AI access opens.
      </p>
      <EventForm
        defaultValues={newEventDefaults(defaults.data?.timezone ?? 'UTC')}
        miroFrameAllowed={isAdmin(user) && defaults.data?.miro_frame_mode_allowed === true}
        submitLabel="Create event"
        pendingLabel="Creating…"
        onSubmit={submit}
        serverError={problem}
        secondaryAction={
          <Link to="/events" className={linkClass}>
            Cancel
          </Link>
        }
      />
    </section>
  )
}

/** /events/:eventId/edit */
export function EditEventPage() {
  const { eventId = '' } = useParams()
  const event = useEvent(eventId)
  const client = useQueryClient()
  const user = useCurrentUser()
  const onSaved = useSaved()
  const { problem, run } = useSave()

  if (event.isPending) {
    return (
      <p role="status" className="text-muted-foreground">
        Loading the event…
      </p>
    )
  }
  if (event.isError) {
    return (
      <Alert variant="destructive" role="alert">
        <AlertTitle>We couldn't load this event.</AlertTitle>
        <AlertDescription>
          <p>{errorMessage(event.error)}</p>
        </AlertDescription>
      </Alert>
    )
  }
  const current = event.data
  const locked = current.locked_fields
    .map(formFieldOf)
    .filter((field): field is EventFormField => field !== null)

  const submit = (values: EventFormValues, dirty: DirtyFields) =>
    run(async () => {
      onSaved(await updateEvent(client, current.id, toEventChanges(values, dirty)), 'updated')
    })

  return (
    <section className="max-w-3xl space-y-6">
      <h1 className="text-2xl">Edit {current.name}</h1>
      {locked.length > 0 && (
        <Alert variant="info">
          <AlertTitle>Some of this event's setup is locked</AlertTitle>
          <AlertDescription>
            <p>
              AI access has opened, so its times, time zone and default budgets can't change any
              more. You can still change the name, the team limits and the spend cap.
            </p>
          </AlertDescription>
        </Alert>
      )}
      <EventForm
        key={current.updated_at}
        defaultValues={formValuesOf(current)}
        savedOpening={Date.parse(current.window_opens_at)}
        lockedFields={locked}
        miroFrameAllowed={isAdmin(user) && current.miro_frame_mode_allowed}
        submitLabel="Save changes"
        pendingLabel="Saving…"
        onSubmit={submit}
        serverError={problem}
        secondaryAction={
          <Link to={`/events/${current.id}`} className={linkClass}>
            Cancel
          </Link>
        }
      />
    </section>
  )
}
