import { useQueryClient } from '@tanstack/react-query'
import { ExternalLink, ImageOff, Search } from 'lucide-react'
import { useEffect, useId, useRef, useState, type SyntheticEvent } from 'react'

import { ApiError } from '../../../app/auth/session'
import { Alert, AlertDescription, AlertTitle } from '../../../components/ui/alert'
import { Button } from '../../../components/ui/button'
import { EmptyState } from '../../../components/ui/empty-state'
import { Input } from '../../../components/ui/input'
import { Label } from '../../../components/ui/label'
import { focusRing } from '../../../components/ui/styles'
import { errorMessage, useTeam } from '../../teams/api'
import type { TeamPageSection, TeamPageSectionProps } from '../registry'
import {
  inspirationQueryKey,
  mobbinUrl,
  NOT_SET_UP_CODES,
  QUOTA_CODES,
  searchInspiration,
  useInspirationStatus,
  type InspirationResult,
  type InspirationResults,
  type InspirationSearch,
} from './_inspiration-api'

type Kind = InspirationSearch['kind']
type Platform = InspirationSearch['platform']

type Phase =
  | { step: 'idle' }
  | { step: 'searching' }
  | { step: 'done'; results: InspirationResults }
  | { step: 'failed'; error: ApiError | Error }

const KINDS: { value: Kind; label: string }[] = [
  { value: 'screen', label: 'Screens' },
  { value: 'flow', label: 'Flows (several steps)' },
]
const PLATFORMS: { value: Platform; label: string }[] = [
  { value: 'web', label: 'Web' },
  { value: 'ios', label: 'iPhone' },
]

/** The design gateway's refusals (rate, Mobbin busy or failing) are already plain words with a
 * next step; anything else gets the app's usual wording. */
function searchError(error: ApiError | Error): string {
  if (error instanceof ApiError && /^(design|upstream)_/.test(error.code)) return error.message
  return errorMessage(error)
}

/** Mobbin's terms: credit Mobbin, and the images are for inspiration, not for copying. */
function Credit() {
  return (
    <p className="text-sm text-muted-foreground">
      Screens and flows from{' '}
      <a
        href="https://mobbin.com"
        target="_blank"
        rel="noopener noreferrer"
        className="font-medium text-foreground underline underline-offset-4"
      >
        Mobbin
        <span className="sr-only"> (opens in a new tab)</span>
      </a>
      , through FaithTech’s account. For inspiration only: talk about the ideas and make them your
      own; don’t copy these images into your app.
    </p>
  )
}

function Choice<T extends string>({
  legend,
  name,
  options,
  value,
  onChange,
}: {
  legend: string
  name: string
  options: { value: T; label: string }[]
  value: T
  onChange: (value: T) => void
}) {
  return (
    <fieldset className="space-y-2">
      <legend className="text-sm font-medium">{legend}</legend>
      <div className="flex flex-wrap gap-x-5 gap-y-2">
        {options.map((option) => (
          <label key={option.value} className="flex items-center gap-2 text-sm">
            <input
              type="radio"
              name={name}
              value={option.value}
              checked={value === option.value}
              onChange={() => {
                onChange(option.value)
              }}
              className="size-4 accent-primary"
            />
            {option.label}
          </label>
        ))}
      </div>
    </fieldset>
  )
}

function ResultCard({ result }: { result: InspirationResult }) {
  const [broken, setBroken] = useState(false)
  const image = broken ? null : mobbinUrl(result.image_url)
  const link = mobbinUrl(result.link)
  const title = result.title || 'Untitled'
  const app = result.app || 'an app'
  return (
    <li className="flex flex-col overflow-hidden rounded-lg border bg-card text-card-foreground">
      <div className="aspect-[3/4] overflow-hidden bg-muted">
        {image ? (
          <img
            src={image}
            alt={`${title}, from ${app}`}
            loading="lazy"
            decoding="async"
            referrerPolicy="no-referrer"
            className="size-full object-cover object-top"
            onError={() => {
              setBroken(true)
            }}
          />
        ) : (
          <div className="flex size-full flex-col items-center justify-center gap-2 p-3 text-center text-sm text-muted-foreground">
            <ImageOff aria-hidden="true" className="size-6" />
            No preview
          </div>
        )}
      </div>
      <div className="flex flex-1 flex-col gap-1 p-3">
        <p className="text-sm font-medium break-words">{title}</p>
        <p className="text-sm text-muted-foreground">
          {app}
          {result.screens ? ` · ${String(result.screens)} screens` : ''}
        </p>
        {link && (
          <a
            href={link}
            aria-label={`View on Mobbin: ${title} (opens in a new tab)`}
            target="_blank"
            rel="noopener noreferrer"
            className="mt-auto inline-flex items-center gap-1 pt-1 text-sm font-medium underline underline-offset-4"
          >
            View on Mobbin
            <ExternalLink aria-hidden="true" className="size-3.5" />
          </a>
        )}
      </div>
    </li>
  )
}

function nounOf(results: InspirationResults) {
  return results.kind === 'flow' ? 'flows' : 'screens'
}

/** What a search found, in words: shown, and announced by screen readers (live region). */
function Summary({ results }: { results: InspirationResults }) {
  if (results.results.length === 0) {
    return (
      <EmptyState
        icon={<Search />}
        title={`Nothing matched “${results.query}”`}
        description="Try fewer or more general words, like “donation”, “sign up” or “checkout”."
      />
    )
  }
  return (
    <p className="text-sm text-muted-foreground">
      {results.results.length} {nounOf(results)} for “{results.query}”
    </p>
  )
}

function Results({ results }: { results: InspirationResults }) {
  if (results.results.length === 0) return null
  return (
    <ul
      aria-label={`Mobbin ${nounOf(results)} for “${results.query}”`}
      className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4"
    >
      {results.results.map((result) => (
        <ResultCard key={result.id} result={result} />
      ))}
    </ul>
  )
}

function SearchesLeft({ left, limit }: { left: number; limit: number }) {
  return (
    <p className="text-sm text-muted-foreground">
      {left} of {limit} design searches left for your team. Searches here and from Claude Code share
      them.
    </p>
  )
}

/**
 * "Design inspiration" (E10.S3, DES-06): any member of the team searches real app screens and
 * flows on Mobbin, through the design gateway, without a terminal or a Mobbin login. Each
 * search uses one of the team's design searches (shared with Claude Code). States: loading,
 * switched off (D-02), not set up, not available now (window, approval), ready, searching,
 * results, nothing found, error, and quota reached.
 */
function Inspiration({ teamId }: TeamPageSectionProps) {
  const team = useTeam(teamId).data
  const status = useInspirationStatus(teamId, team !== undefined)
  const client = useQueryClient()
  const inputId = useId()
  const hintId = useId()
  const [query, setQuery] = useState('')
  const [kind, setKind] = useState<Kind>('screen')
  const [platform, setPlatform] = useState<Platform>('web')
  const [phase, setPhase] = useState<Phase>({ step: 'idle' })
  const [quota, setQuota] = useState<{ message: string; at: number } | null>(null)
  const searched = useRef(false)
  const quotaAlert = useRef<HTMLDivElement>(null)

  const data = status.data
  // A refused search's quota message holds until the status, asked after it, says there are
  // searches again (an organiser raised the quota).
  const quotaHolds = quota !== null && !(data?.state === 'ready' && status.dataUpdatedAt > quota.at)
  const reached = data?.state === 'quota_reached' || quotaHolds

  // The search form goes away when the quota runs out: move focus to the message instead of
  // losing it, but only after a search here (not when the page opens on a used-up quota).
  useEffect(() => {
    if (reached && searched.current) quotaAlert.current?.focus()
  }, [reached])

  if (!team) return null

  if (status.isPending) {
    return (
      <p role="status" className="text-muted-foreground">
        Loading design inspiration…
      </p>
    )
  }
  if (!data) {
    if (status.error instanceof ApiError && status.error.status === 404) {
      return (
        <p className="text-muted-foreground">
          Only the team’s members can search for design inspiration.
        </p>
      )
    }
    return (
      <Alert variant="destructive" role="alert">
        <AlertTitle>We couldn’t load design inspiration.</AlertTitle>
        <AlertDescription>
          <p>{errorMessage(status.error)}</p>
          <div>
            <Button variant="outline" size="sm" onClick={() => void status.refetch()}>
              Try again
            </Button>
          </div>
        </AlertDescription>
      </Alert>
    )
  }

  if (data.state === 'off') {
    return (
      <div className="space-y-2" data-testid="inspiration-off">
        <p>
          Look through real app screens from well-known apps to see how others designed the same
          kind of screen before you design yours.
        </p>
        <p className="text-muted-foreground">{data.message}</p>
      </div>
    )
  }
  if (data.state === 'not_set_up') {
    return (
      <div className="space-y-1" data-testid="inspiration-not-set-up">
        <p className="font-medium">Not set up yet</p>
        <p className="text-muted-foreground">{data.message}</p>
      </div>
    )
  }
  if (data.state === 'unavailable') {
    return <p className="text-muted-foreground">{data.message}</p>
  }

  const searching = phase.step === 'searching'
  const trimmed = query.trim()
  const blocked = searching || trimmed.length < 2

  async function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault()
    // Nothing is disabled while a search runs (that would drop keyboard focus): a second
    // submit is ignored here instead.
    if (blocked || reached) return
    searched.current = true
    setPhase({ step: 'searching' })
    try {
      const results = await searchInspiration(client, teamId, { query: trimmed, kind, platform })
      setPhase({ step: 'done', results })
    } catch (error) {
      const failure = error instanceof Error ? error : new Error(String(error))
      if (failure instanceof ApiError && QUOTA_CODES.has(failure.code)) {
        setQuota({ message: failure.message, at: Date.now() })
        setPhase({ step: 'idle' })
      } else if (
        failure instanceof ApiError &&
        (NOT_SET_UP_CODES.has(failure.code) || failure.status === 403 || failure.status === 404)
      ) {
        setPhase({ step: 'idle' })
      } else {
        setPhase({ step: 'failed', error: failure })
      }
    }
    // The counts (and the state) come from the server; looking again spends nothing.
    void client.invalidateQueries({ queryKey: inspirationQueryKey(teamId) })
  }

  const kept = phase.step === 'done' ? phase.results : null
  return (
    <div className="space-y-4">
      <p>
        Look through real app screens from well-known apps to see how others designed the same kind
        of screen before you design yours.
      </p>
      {reached ? (
        <Alert
          ref={quotaAlert}
          tabIndex={-1}
          className={focusRing}
          variant="warning"
          role="status"
          data-testid="inspiration-quota"
        >
          <AlertTitle>Design quota reached</AlertTitle>
          <AlertDescription>
            <p>{quotaHolds ? quota.message : data.message}</p>
          </AlertDescription>
        </Alert>
      ) : (
        <form
          className="space-y-4"
          aria-label="Search design inspiration"
          onSubmit={(event) => void submit(event)}
        >
          <div className="space-y-2">
            <Label htmlFor={inputId}>What are you designing?</Label>
            <div className="flex flex-col gap-2 sm:flex-row">
              <Input
                id={inputId}
                type="search"
                value={query}
                minLength={2}
                maxLength={200}
                required
                aria-describedby={hintId}
                placeholder="donation flow"
                autoComplete="off"
                onChange={(event) => {
                  setQuery(event.target.value)
                }}
              />
              <Button type="submit" aria-disabled={blocked}>
                <Search aria-hidden="true" />
                {searching ? 'Searching…' : 'Search'}
              </Button>
            </div>
            <p id={hintId} className="text-sm text-muted-foreground">
              A few words, like “donation flow”, “sign up” or “checkout”. Each search uses one of
              your team’s design searches.
            </p>
          </div>
          <div className="flex flex-col gap-4 sm:flex-row sm:gap-10">
            <Choice
              legend="Look for"
              name={`${inputId}-kind`}
              options={KINDS}
              value={kind}
              onChange={setKind}
            />
            <Choice
              legend="Made for"
              name={`${inputId}-platform`}
              options={PLATFORMS}
              value={platform}
              onChange={setPlatform}
            />
          </div>
        </form>
      )}
      {typeof data.searches_left === 'number' &&
        typeof data.searches_limit === 'number' &&
        !reached && <SearchesLeft left={data.searches_left} limit={data.searches_limit} />}
      {status.isError && (
        <Alert variant="destructive" role="alert" data-testid="inspiration-refresh-failed">
          <AlertDescription>
            <p>We couldn’t check how many design searches your team has left.</p>
            <div>
              <Button variant="outline" size="sm" onClick={() => void status.refetch()}>
                Check again
              </Button>
            </div>
          </AlertDescription>
        </Alert>
      )}
      <div role="status" aria-live="polite" data-testid="inspiration-announce">
        {searching && <p className="text-muted-foreground">Searching Mobbin…</p>}
        {!searching && kept && <Summary results={kept} />}
      </div>
      {phase.step === 'failed' && (
        <Alert variant="destructive" role="alert">
          <AlertTitle>That search didn’t work.</AlertTitle>
          <AlertDescription>
            <p>{searchError(phase.error)}</p>
          </AlertDescription>
        </Alert>
      )}
      {!searching && kept && <Results results={kept} />}
      <Credit />
    </div>
  )
}

export const section: TeamPageSection = {
  id: 'inspiration',
  title: 'Design inspiration',
  linkLabel: 'Go to Design inspiration',
  order: 20,
  group: 'ideas',
  Component: Inspiration,
  visible: (team) => team.status !== 'withdrawn',
}
