import { zodResolver } from '@hookform/resolvers/zod'
import { useMemo, type ReactNode } from 'react'
import { Controller, useForm, useWatch, type FieldErrors } from 'react-hook-form'

import { Alert, AlertDescription, AlertTitle } from '../../components/ui/alert'
import { Button } from '../../components/ui/button'
import { Checkbox } from '../../components/ui/checkbox'
import { FormField } from '../../components/ui/form-field'
import { Input } from '../../components/ui/input'
import { inputClasses } from '../../components/ui/styles'
import {
  eventFormSchema,
  formFieldOf,
  type EventFormField,
  type EventFormInput,
  type EventFormValues,
} from './form'
import { timeZoneOptions } from './timezone'

export type DirtyFields = Partial<Record<EventFormField, boolean | undefined>>

/** What a save can come back with: the API's messages by API field name. */
export type FieldProblems = Readonly<Record<string, string>>

export interface EventFormProps {
  defaultValues: EventFormInput
  submitLabel: string
  pendingLabel: string
  /** Save; resolve with the API's field messages when it refused, to show next to fields. */
  onSubmit: (values: EventFormValues, dirty: DirtyFields) => Promise<FieldProblems | undefined>
  /** What the API said went wrong, in plain words. */
  serverError?: string | null
  /** Shown next to the submit button, e.g. a Cancel link. */
  secondaryAction?: ReactNode
  /** The saved AI-access opening (ms) when editing: it isn't re-checked against the clock. */
  savedOpening?: number
  /** Form fields that can't change any more (AI access has opened). */
  lockedFields?: readonly EventFormField[]
  /**
   * One shared Miro board may be chosen: the server allows that fallback and the person is an
   * admin (ADR-007, E08.S1). The API checks the same.
   */
  miroFrameAllowed?: boolean
}

function countErrors(errors: FieldErrors<EventFormInput>): number {
  return Object.keys(errors).length
}

const LOCKED_HELP = 'Locked: AI access has opened.'
const FRAME_LABEL = 'One shared board, with a frame for each team'

/** Create and edit share this form. Rules: `form.ts` (they match the API's). */
export function EventForm({
  defaultValues,
  submitLabel,
  pendingLabel,
  onSubmit,
  serverError,
  secondaryAction,
  savedOpening,
  lockedFields = [],
  miroFrameAllowed = false,
}: EventFormProps) {
  const schema = useMemo(() => eventFormSchema(savedOpening), [savedOpening])
  const {
    register,
    handleSubmit,
    setError,
    control,
    formState: { errors, isSubmitting, isSubmitted, dirtyFields },
  } = useForm<EventFormInput, unknown, EventFormValues>({
    resolver: zodResolver(schema),
    defaultValues,
  })
  const zones = useMemo(() => timeZoneOptions(defaultValues.timezone), [defaultValues.timezone])
  const problems = countErrors(errors)
  const zone = useWatch({ control, name: 'timezone' })
  const miroMode = useWatch({ control, name: 'miro_mode' })
  const locked = (field: EventFormField) => lockedFields.includes(field)
  const message = (field: EventFormField) => errors[field]?.message
  const help = (field: EventFormField, text?: string) => (locked(field) ? LOCKED_HELP : text)
  // A choice to make only when one shared board is allowed, or to leave it (a manager may always
  // go back to a board per team).
  const canPickMiroMode =
    !locked('miro_mode') && (miroFrameAllowed || defaultValues.miro_mode === 'frame_per_team')

  const submit = handleSubmit(async (values) => {
    const refused = await onSubmit(values, dirtyFields)
    for (const [apiField, text] of Object.entries(refused ?? {})) {
      const field = formFieldOf(apiField)
      if (field) setError(field, { type: 'server', message: text }, { shouldFocus: true })
    }
  })

  const time = (field: EventFormField, label: string, description?: string) => (
    <FormField label={label} description={help(field, description)} error={message(field)} required>
      <Input type="datetime-local" readOnly={locked(field)} {...register(field)} />
    </FormField>
  )
  const count = (field: EventFormField, label: string, min: number, description?: string) => (
    <FormField label={label} description={help(field, description)} error={message(field)} required>
      <Input
        type="number"
        inputMode="numeric"
        min={min}
        step={1}
        readOnly={locked(field)}
        {...register(field, { valueAsNumber: true })}
      />
    </FormField>
  )

  return (
    <form
      noValidate
      className="space-y-8"
      onSubmit={(event) => {
        void submit(event)
      }}
    >
      {isSubmitted && problems > 0 && (
        <Alert variant="destructive" role="alert">
          <AlertTitle>
            Not quite ready: {problems === 1 ? '1 field needs' : `${String(problems)} fields need`}{' '}
            attention.
          </AlertTitle>
        </Alert>
      )}
      {serverError && (
        <Alert variant="destructive" role="alert">
          <AlertTitle>We couldn't save the event.</AlertTitle>
          <AlertDescription>
            <p>{serverError}</p>
          </AlertDescription>
        </Alert>
      )}

      <fieldset className="grid items-start gap-4">
        <legend className="mb-2 text-lg font-semibold">About the event</legend>
        <FormField label="Event name" error={message('name')} required>
          <Input autoComplete="off" maxLength={120} {...register('name')} />
        </FormField>
      </fieldset>

      <fieldset className="grid items-start gap-4 md:grid-cols-3">
        <legend className="mb-2 text-lg font-semibold">When</legend>
        <FormField
          className="md:col-span-3"
          label="Time zone"
          description={help(
            'timezone',
            'Where the event happens. Enter every time below in this time zone.',
          )}
          error={message('timezone')}
          required
        >
          {locked('timezone') ? (
            <Input readOnly {...register('timezone')} />
          ) : (
            <select className={`${inputClasses} h-10`} {...register('timezone')}>
              {zones.map((name) => (
                <option key={name} value={name}>
                  {name}
                </option>
              ))}
            </select>
          )}
        </FormField>
        <p className="text-sm text-muted-foreground md:col-span-3" data-testid="time-zone-note">
          Times are in the event's time zone ({zone}).
        </p>
        {time('starts_at', 'Starts')}
        {time('build_starts_at', 'Building starts', 'When teams start building.')}
        {time('ends_at', 'Ends')}
      </fieldset>

      <fieldset className="grid items-start gap-4 md:grid-cols-2">
        <legend className="mb-2 text-lg font-semibold">AI access</legend>
        <p className="text-sm text-muted-foreground md:col-span-2">
          When teams can start, and must stop, using Claude and design inspiration (Mobbin). It
          lasts at least an hour. Once AI access opens, times, time zone and default budgets are
          locked.
        </p>
        {time(
          'window_opens_at',
          'AI access opens',
          'Up to 7 days before the event, so builders can set up.',
        )}
        {time('window_closes_at', 'AI access closes')}
      </fieldset>

      <fieldset className="grid items-start gap-4 md:grid-cols-2">
        <legend className="mb-2 text-lg font-semibold">Teams and budgets</legend>
        {count('max_teams', 'Most teams', 1)}
        {count('max_team_size', 'Most people per team', 1)}
        {count('ai_tokens', 'AI tokens per team', 0, 'For the whole event. Use 0 to turn AI off.')}
        {count('ai_requests', 'AI requests per team', 0, 'For the whole event.')}
        {count(
          'design_requests',
          'Design searches per team',
          0,
          'Mobbin searches for the whole event. Use 0 to turn them off.',
        )}
        {count(
          'spend_cap_usd',
          'Spend cap per team (US dollars)',
          1,
          "A hard limit on what one team can cost. It pays for the team's hosting, database and builds while AI access is open; what is left is its AI budget.",
        )}
      </fieldset>

      <fieldset className="grid items-start gap-4">
        <legend className="mb-2 text-lg font-semibold">Approving teams</legend>
        <Controller
          control={control}
          name="auto_approve_teams"
          render={({ field }) => (
            <FormField
              layout="inline"
              label="Approve teams automatically"
              description="Teams are approved as they register, up to the most teams above. Leave this off to approve each team yourself. You can reject a team either way."
            >
              <Checkbox
                name={field.name}
                ref={field.ref}
                checked={field.value}
                onBlur={field.onBlur}
                onCheckedChange={(checked) => {
                  field.onChange(checked === true)
                }}
              />
            </FormField>
          )}
        />
      </fieldset>

      <fieldset className="grid items-start gap-4">
        <legend className="mb-2 text-lg font-semibold">Brainstorming</legend>
        {canPickMiroMode ? (
          <FormField
            label="Miro boards"
            description={help(
              'miro_mode',
              "Each team's board is on its team page, and anyone on the team can edit it without a Miro account. Use one shared board only if FaithTech's Miro plan can't give every team its own. A change applies to teams approved after it.",
            )}
            error={message('miro_mode')}
          >
            <select className={`${inputClasses} h-10`} {...register('miro_mode')}>
              <option value="board_per_team">A board for each team (recommended)</option>
              {(miroFrameAllowed || defaultValues.miro_mode === 'frame_per_team') && (
                <option value="frame_per_team">
                  One shared board, with a frame for each team (less private)
                </option>
              )}
            </select>
          </FormField>
        ) : (
          <div className="space-y-1">
            <p className="font-medium">Miro boards</p>
            <p>{miroMode === 'frame_per_team' ? FRAME_LABEL : 'A board for each team'}</p>
            <p className="text-sm text-muted-foreground">
              {locked('miro_mode')
                ? LOCKED_HELP
                : "Each team's board is on its team page, and anyone on the team can edit it without a Miro account."}
            </p>
          </div>
        )}
        {miroMode === 'frame_per_team' && (
          <Alert variant="warning" role="note">
            <AlertTitle>Every team can see and edit every other team's frame.</AlertTitle>
            <AlertDescription>
              <p>
                With one shared board, teams aren't kept apart: anyone with the link can change or
                delete any team's work. Use it only if a board for each team isn't possible.
              </p>
            </AlertDescription>
          </Alert>
        )}
      </fieldset>

      <div className="flex flex-wrap items-center gap-3">
        <Button type="submit" disabled={isSubmitting}>
          {isSubmitting ? pendingLabel : submitLabel}
        </Button>
        {secondaryAction}
      </div>
    </form>
  )
}
