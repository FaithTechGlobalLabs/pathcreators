import { useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'

import { ApiError, useCurrentUser } from '../../app/auth/session'
import { NotFoundState } from '../../app/NotFound'
import { Breadcrumbs } from '../../components/ui/breadcrumbs'
import { Button } from '../../components/ui/button'
import { ErrorState } from '../../components/ui/error-state'
import { PageHeader } from '../../components/ui/page-header'
import { Skeleton } from '../../components/ui/skeleton'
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
import { canCreateEvents, isAdmin } from './helpers'
import { useNow } from './phase'
import { preferredTimeZone } from './timezone'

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

function FormSkeleton() {
  return (
    <div className="grid gap-section" aria-busy="true">
      <p role="status" className="sr-only">
        Getting the form ready…
      </p>
      {[0, 1, 2].map((i) => (
        <div key={i} className="grid gap-4 md:grid-cols-[18rem_1fr]">
          <div className="grid content-start gap-2">
            <Skeleton className="h-5 w-32" />
            <Skeleton className="h-4 w-48" />
          </div>
          <Skeleton className="h-40 rounded-lg" />
        </div>
      ))}
    </div>
  )
}

/** /events/new */
export function NewEventPage() {
  const client = useQueryClient()
  const navigate = useNavigate()
  const user = useCurrentUser()
  const defaults = useEventDefaults()
  const onSaved = useSaved()
  const { problem, run } = useSave()
  const crumbs = (
    <Breadcrumbs items={[{ label: 'Events', to: '/events' }, { label: 'New event' }]} />
  )

  if (!canCreateEvents(user)) {
    return (
      <div className="mx-auto w-full max-w-content">
        {crumbs}
        <ErrorState
          title="Create an event"
          reason="Only FaithTech admins and event managers for every event can create events. Ask a FaithTech admin if you need one."
          primaryAction={
            <Button asChild variant="outline">
              <Link to="/events">Back to events</Link>
            </Button>
          }
        />
      </div>
    )
  }

  const submit = (values: EventFormValues) =>
    run(async () => {
      onSaved(await createEvent(client, toEventInput(values)), 'created')
    })

  return (
    <div className="mx-auto w-full max-w-content">
      <PageHeader
        breadcrumbs={crumbs}
        title="Create an event"
        description="Set the dates, when AI access opens and closes, and how many teams can join. You can change all of it until AI access opens."
      />
      {defaults.isPending ? (
        <FormSkeleton />
      ) : (
        <EventForm
          defaultValues={newEventDefaults(preferredTimeZone(defaults.data?.timezone ?? 'UTC'))}
          miroFrameAllowed={isAdmin(user) && defaults.data?.miro_frame_mode_allowed === true}
          submitLabel="Create event"
          pendingLabel="Creating…"
          onSubmit={submit}
          serverError={problem}
          onCancel={() => void navigate('/events')}
        />
      )}
    </div>
  )
}

/** /events/:eventId/edit */
export function EditEventPage() {
  const { eventId = '' } = useParams()
  const event = useEvent(eventId)
  const client = useQueryClient()
  const navigate = useNavigate()
  const user = useCurrentUser()
  const onSaved = useSaved()
  const { problem, run } = useSave()
  const now = useNow()

  const crumbs = (name: string) => (
    <Breadcrumbs
      items={[
        { label: 'Events', to: '/events' },
        { label: name, to: `/events/${eventId}` },
        { label: 'Edit' },
      ]}
    />
  )

  if (event.isPending) {
    return (
      <div className="mx-auto w-full max-w-content">
        <div className="grid gap-3 border-b pb-6">
          <Skeleton className="h-4 w-40" />
          <Skeleton className="h-8 w-1/2" />
        </div>
        <div className="pt-6">
          <FormSkeleton />
        </div>
      </div>
    )
  }
  if (event.isError) {
    if (event.error instanceof ApiError && event.error.status === 404) {
      return (
        <NotFoundState
          title="We can't find that event"
          reason="It may have been removed, or you may not manage it."
          backTo="/events"
          backLabel="Go to events"
        />
      )
    }
    return (
      <div className="mx-auto w-full max-w-content">
        <ErrorState
          title="We couldn't load this event"
          reason={errorMessage(event.error)}
          primaryAction={
            <Button asChild variant="outline">
              <Link to="/events">Back to events</Link>
            </Button>
          }
        />
      </div>
    )
  }
  const current = event.data
  const locked = current.locked_fields
    .map(formFieldOf)
    .filter((field): field is EventFormField => field !== null)

  // Once AI access opens, only an admin may raise the spend cap (R-20, #32).
  const capCeiling =
    !isAdmin(user) && now >= Date.parse(current.window_opens_at)
      ? formValuesOf(current).spend_cap_usd
      : undefined

  const submit = (values: EventFormValues, dirty: DirtyFields) =>
    run(async () => {
      onSaved(await updateEvent(client, current.id, toEventChanges(values, dirty)), 'updated')
    })

  return (
    <div className="mx-auto w-full max-w-content">
      <PageHeader
        breadcrumbs={crumbs(current.name)}
        title={`Edit ${current.name}`}
        description={
          locked.length > 0
            ? capCeiling === undefined
              ? "AI access has opened, so its times, time zone and default budgets can't change any more. You can still change the name, the team limits and the spend cap."
              : "AI access has opened, so its times, time zone and default budgets can't change any more. You can still change the name and the team limits, and lower the spend cap."
            : 'You can change all of it until AI access opens.'
        }
        actions={
          <Button asChild variant="ghost">
            <Link to={`/events/${current.id}`}>Cancel</Link>
          </Button>
        }
      />
      <EventForm
        key={current.updated_at}
        mode="edit"
        defaultValues={formValuesOf(current)}
        savedOpening={Date.parse(current.window_opens_at)}
        lockedFields={locked}
        miroFrameAllowed={isAdmin(user) && current.miro_frame_mode_allowed}
        spendCapCeiling={capCeiling}
        submitLabel="Save changes"
        pendingLabel="Saving…"
        onSubmit={submit}
        serverError={problem}
        onCancel={() => void navigate(`/events/${current.id}`)}
      />
    </div>
  )
}
