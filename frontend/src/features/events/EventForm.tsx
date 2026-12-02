import { zodResolver } from '@hookform/resolvers/zod'
import { LockIcon } from 'lucide-react'
import { useMemo } from 'react'
import { Controller, useForm, useWatch, type FieldErrors } from 'react-hook-form'

import { Alert, AlertDescription, AlertTitle } from '../../components/ui/alert'
import { Button } from '../../components/ui/button'
import { Checkbox } from '../../components/ui/checkbox'
import { ErrorSummary } from '../../components/ui/error-summary'
import { FormField } from '../../components/ui/form-field'
import { Input } from '../../components/ui/input'
import { Select } from '../../components/ui/select'
import { SettingsSection } from '../../components/ui/settings-section'
import { StickyActionBar, StickySaveBar } from '../../components/ui/sticky-action-bar'
import { AmountInput } from './AmountInput'
import {
  eventFormSchema,
  formFieldOf,
  type EventFormField,
  type EventFormInput,
  type EventFormValues,
} from './form'
import { formatDateTime } from './format'
import { addMinutes, timeZoneOptions, wallTimeToIso } from './timezone'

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
  /** Where Cancel goes. */
  onCancel: () => void
  /**
   * `create`: the bar with Cancel and the submit button is always there. `edit`: it shows once
   * something changed ("Unsaved changes"), with Discard.
   */
  mode?: 'create' | 'edit'
  /** The saved AI-access opening (ms) when editing: it isn't re-checked against the clock. */
  savedOpening?: number
  /** Form fields that can't change any more (AI access has opened). */
  lockedFields?: readonly EventFormField[]
  /**
   * One shared Miro board may be chosen: the server allows that fallback and the person is an
   * admin (ADR-007, E08.S1). The API checks the same.
   */
  miroFrameAllowed?: boolean
  /**
   * The spend cap may only go down (an event manager after AI access opened; only an admin may
   * raise it then, R-20): the saved cap, in dollars. The API checks the same.
   */
  spendCapCeiling?: number
}

const CAP_LOCKED_HELP =
  'AI access has opened, so only an admin can raise the spend cap. You can still lower it.'

/** Field order on the page, so the error summary lists problems top to bottom. */
const ORDER: EventFormField[] = [
  'name',
  'timezone',
  'starts_at',
  'build_starts_at',
  'ends_at',
  'window_opens_at',
  'window_closes_at',
  'max_teams',
  'max_team_size',
  'auto_approve_teams',
  'ai_tokens',
  'ai_requests',
  'design_requests',
  'spend_cap_usd',
  'miro_mode',
]

/** The id of a field's control, for labels and the error summary's links. */
const fieldId = (field: EventFormField) => `event-${field.replace(/_/g, '-')}`

function errorList(errors: FieldErrors<EventFormInput>) {
  return ORDER.flatMap((field) => {
    const message = errors[field]?.message
    return message ? [{ fieldId: fieldId(field), message }] : []
  })
}

const LOCKED_HELP = 'Locked: AI access has opened.'
const FRAME_LABEL = 'One shared board, with a frame for each team'

/**
 * Create and edit share this form (C-10): settings sections (title and help on the left, fields
 * on the right), units next to the numbers, grouped digits, a summary of problems that links to
 * each field, and a save bar that stays in reach. Rules: `form.ts` (they match the API's).
 */
export function EventForm({
  defaultValues,
  submitLabel,
  pendingLabel,
  onSubmit,
  serverError,
  onCancel,
  mode = 'create',
  savedOpening,
  lockedFields = [],
  miroFrameAllowed = false,
  spendCapCeiling,
}: EventFormProps) {
  const schema = useMemo(
    () => eventFormSchema(savedOpening, spendCapCeiling),
    [savedOpening, spendCapCeiling],
  )
  const {
    register,
    handleSubmit,
    setError,
    setValue,
    getValues,
    reset,
    control,
    formState: { errors, isSubmitting, isSubmitted, isDirty, dirtyFields },
  } = useForm<EventFormInput, unknown, EventFormValues>({
    resolver: zodResolver(schema),
    defaultValues,
    // The error summary takes focus instead, and links to each field (C-10).
    shouldFocusError: false,
  })
  const zones = useMemo(() => timeZoneOptions(defaultValues.timezone), [defaultValues.timezone])
  const problems = errorList(errors)
  const zone = useWatch({ control, name: 'timezone' })
  const miroMode = useWatch({ control, name: 'miro_mode' })
  const locked = (field: EventFormField) => lockedFields.includes(field)
  const message = (field: EventFormField) => errors[field]?.message
  const help = (field: EventFormField, text?: string) => (locked(field) ? LOCKED_HELP : text)
  // A choice to make only when one shared board is allowed, or to leave it (a manager may always
  // go back to a board per team).
  const canPickMiroMode =
    !locked('miro_mode') && (miroFrameAllowed || defaultValues.miro_mode === 'frame_per_team')
  const timesLocked = locked('starts_at')

  const submit = handleSubmit(async (values) => {
    const refused = await onSubmit(values, dirtyFields)
    for (const [apiField, text] of Object.entries(refused ?? {})) {
      const field = formFieldOf(apiField)
      if (field) setError(field, { type: 'server', message: text }, { shouldFocus: true })
    }
  })

  /**
   * Sensible defaults: once the start is set, fill the times still empty with a typical build
   * night (building 30 minutes in, six hours long, AI access for the whole of it). Every one
   * stays editable.
   */
  const fillFromStart = (start: string) => {
    const empty = (field: EventFormField) => getValues(field) === ''
    const set = (field: EventFormField, value: string) => {
      if (value && empty(field)) setValue(field, value, { shouldDirty: true })
    }
    set('build_starts_at', addMinutes(start, 30))
    set('ends_at', addMinutes(start, 6 * 60))
    set('window_opens_at', start)
    set('window_closes_at', addMinutes(start, 6 * 60 - 30))
  }

  const time = (field: EventFormField, label: string, description?: string) => {
    const registered = register(field)
    return (
      <FormField label={label} description={help(field, description)} error={message(field)}>
        <Input
          id={fieldId(field)}
          type="datetime-local"
          readOnly={locked(field)}
          aria-required
          {...registered}
          onChange={(event) => {
            void registered.onChange(event)
            if (field === 'starts_at' && mode === 'create') fillFromStart(event.target.value)
          }}
        />
      </FormField>
    )
  }
  const amount = (
    field: EventFormField,
    label: string,
    unit: { prefix?: string; suffix?: string },
    description?: string,
  ) => (
    <Controller
      control={control}
      name={field}
      render={({ field: f }) => (
        <FormField label={label} description={help(field, description)} error={message(field)}>
          <AmountInput
            id={fieldId(field)}
            name={f.name}
            ref={f.ref}
            value={typeof f.value === 'number' ? f.value : Number.NaN}
            onValueChange={f.onChange}
            onBlur={f.onBlur}
            readOnly={locked(field)}
            aria-required
            prefix={unit.prefix}
            suffix={unit.suffix}
          />
        </FormField>
      )}
    />
  )

  const bar =
    mode === 'create' ? (
      <StickyActionBar width="content">
        <Button type="button" variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
        <Button type="submit" busy={isSubmitting}>
          {isSubmitting ? pendingLabel : submitLabel}
        </Button>
      </StickyActionBar>
    ) : (
      <StickySaveBar
        width="content"
        dirty={isDirty}
        saving={isSubmitting}
        saveLabel={submitLabel}
        savingLabel={pendingLabel}
        onDiscard={() => {
          reset(defaultValues)
        }}
      />
    )

  return (
    <form
      noValidate
      className="grid"
      onSubmit={(event) => {
        void submit(event)
      }}
    >
      {isSubmitted && problems.length > 0 && (
        <ErrorSummary
          className="mb-6"
          title={`Not quite ready: ${problems.length === 1 ? '1 field needs' : `${String(problems.length)} fields need`} attention.`}
          errors={problems}
        />
      )}
      {serverError && (
        <Alert variant="destructive" role="alert" className="mb-6">
          <AlertTitle>We couldn't save the event.</AlertTitle>
          <AlertDescription>
            <p>{serverError}</p>
          </AlertDescription>
        </Alert>
      )}

      <SettingsSection
        title="Basics"
        description="The name teams see on their team page and in emails."
      >
        <FormField label="Event name" error={message('name')}>
          <Input
            id={fieldId('name')}
            autoComplete="off"
            maxLength={120}
            aria-required
            {...register('name')}
          />
        </FormField>
        <FormField
          label="Time zone"
          description={help(
            'timezone',
            'Where the event happens. Every time below is in this zone.',
          )}
          error={message('timezone')}
        >
          {locked('timezone') ? (
            <Input id={fieldId('timezone')} readOnly {...register('timezone')} />
          ) : (
            <Select id={fieldId('timezone')} aria-required {...register('timezone')}>
              {zones.map((name) => (
                <option key={name} value={name}>
                  {name}
                </option>
              ))}
            </Select>
          )}
        </FormField>
      </SettingsSection>

      <SettingsSection
        title="Schedule"
        description={
          <>
            <span data-testid="time-zone-note">Times are in the event's time zone ({zone}).</span>{' '}
            {mode === 'create' &&
              'Set the start and we fill in a typical build night; change any of it.'}
            {timesLocked && <LockedNote capCanRise={spendCapCeiling === undefined} />}
          </>
        }
      >
        <div className="grid items-start gap-field md:grid-cols-3">
          {time('starts_at', 'Starts')}
          {time('build_starts_at', 'Building starts', 'When teams start building.')}
          {time('ends_at', 'Ends')}
        </div>
        <SchedulePreview control={control} />
      </SettingsSection>

      <SettingsSection
        title="AI access"
        description="When teams can start, and must stop, using Claude and design inspiration (Mobbin). At least an hour. Once it opens, times, time zone and default budgets are locked."
      >
        <div className="grid items-start gap-field md:grid-cols-2">
          {time(
            'window_opens_at',
            'AI access opens',
            'Up to 7 days before the event, so builders can set up.',
          )}
          {time('window_closes_at', 'AI access closes')}
        </div>
      </SettingsSection>

      <SettingsSection title="Teams" description="How many teams can join, and who approves them.">
        <div className="grid items-start gap-field md:grid-cols-2">
          {amount('max_teams', 'Most teams', { suffix: 'teams' })}
          {amount('max_team_size', 'Most people per team', { suffix: 'people' })}
        </div>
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
                id={fieldId('auto_approve_teams')}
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
      </SettingsSection>

      <SettingsSection
        title="Budgets per team"
        description="Each team's limits for the whole event. The spend cap is the hard stop: it pays for hosting, the database and builds, and what is left is the team's AI budget."
      >
        <div className="grid items-start gap-field md:grid-cols-2">
          {amount(
            'ai_tokens',
            'AI tokens per team',
            { suffix: 'tokens' },
            'For the whole event. Use 0 to turn AI off.',
          )}
          {amount(
            'ai_requests',
            'AI requests per team',
            { suffix: 'requests' },
            'For the whole event.',
          )}
          {amount(
            'design_requests',
            'Design searches per team',
            { suffix: 'searches' },
            'Mobbin searches for the whole event. Use 0 to turn them off.',
          )}
          {amount(
            'spend_cap_usd',
            'Spend cap per team',
            { prefix: '$', suffix: 'USD' },
            spendCapCeiling !== undefined
              ? CAP_LOCKED_HELP
              : "In US dollars. A hard limit on what one team can cost. It pays for the team's hosting, database and builds while AI access is open; what is left is its AI budget.",
          )}
        </div>
      </SettingsSection>

      <SettingsSection
        title="Brainstorming"
        description="Each team's Miro board is on its team page, and anyone on the team can edit it without a Miro account."
      >
        {canPickMiroMode ? (
          <FormField
            label="Miro boards"
            description={help(
              'miro_mode',
              "Use one shared board only if FaithTech's Miro plan can't give every team its own. A change applies to teams approved after it.",
            )}
            error={message('miro_mode')}
          >
            <Select id={fieldId('miro_mode')} {...register('miro_mode')}>
              <option value="board_per_team">A board for each team (recommended)</option>
              {(miroFrameAllowed || defaultValues.miro_mode === 'frame_per_team') && (
                <option value="frame_per_team">
                  One shared board, with a frame for each team (less private)
                </option>
              )}
            </Select>
          </FormField>
        ) : (
          <div className="grid gap-1">
            <p className="text-sm font-medium">Miro boards</p>
            <p>{miroMode === 'frame_per_team' ? FRAME_LABEL : 'A board for each team'}</p>
            {locked('miro_mode') && <p className="text-sm text-muted-foreground">{LOCKED_HELP}</p>}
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
      </SettingsSection>

      {bar}
    </form>
  )
}

function LockedNote({ capCanRise }: { capCanRise: boolean }) {
  return (
    <span className="mt-2 flex items-start gap-1.5">
      <LockIcon aria-hidden="true" className="mt-0.5 size-3.5 shrink-0" />
      <span>
        {capCanRise
          ? 'Locked because AI access has opened. The name, team limits and spend cap still change.'
          : 'Locked because AI access has opened. The name and team limits still change, and the spend cap can go down.'}
      </span>
    </span>
  )
}

/**
 * The schedule in order, as people will read it ("Sat, 10 Mar 2030, 18:00"), so a date typed in
 * the browser's own format is easy to check (audit E-15: the picker follows the browser locale).
 */
function SchedulePreview({
  control,
}: {
  control: ReturnType<typeof useForm<EventFormInput, unknown, EventFormValues>>['control']
}) {
  const [zone, startsAt, buildAt, endsAt, opensAt, closesAt] = useWatch({
    control,
    name: [
      'timezone',
      'starts_at',
      'build_starts_at',
      'ends_at',
      'window_opens_at',
      'window_closes_at',
    ],
  })
  const items: { label: string; value: string }[] = [
    { label: 'AI access opens', value: opensAt },
    { label: 'Starts', value: startsAt },
    { label: 'Building starts', value: buildAt },
    { label: 'AI access closes', value: closesAt },
    { label: 'Ends', value: endsAt },
  ]
  const readable = (value: string): string | null => {
    if (!value) return null
    try {
      const iso = wallTimeToIso(value, zone)
      return formatDateTime(iso, zone)
    } catch {
      return null
    }
  }
  const filled = items
    .map((item) => ({ ...item, text: readable(item.value), at: item.value }))
    .filter((item): item is typeof item & { text: string } => item.text !== null)
    .sort((a, b) => a.at.localeCompare(b.at))
  if (filled.length === 0) return null
  return (
    <div className="grid gap-2 rounded-md bg-subtle p-3 text-sm">
      <p className="font-medium">How it reads</p>
      <ol className="grid gap-1" aria-label="Schedule, in order">
        {filled.map((item) => (
          <li key={item.label} className="flex flex-wrap justify-between gap-x-4">
            <span className="text-muted-foreground">{item.label}</span>
            <span className="tabular-nums">{item.text}</span>
          </li>
        ))}
      </ol>
    </div>
  )
}
