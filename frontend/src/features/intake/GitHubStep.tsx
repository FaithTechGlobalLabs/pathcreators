import { useQueryClient } from '@tanstack/react-query'
import { CircleCheckIcon, ExternalLinkIcon } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'

import { ApiError } from '../../app/auth/session'
import { Alert, AlertDescription, AlertTitle } from '../../components/ui/alert'
import { Button } from '../../components/ui/button'
import { FormField } from '../../components/ui/form-field'
import { Input } from '../../components/ui/input'
import { linkClass } from '../teams/format'
import { errorMessage, saveIntake, type GitHubAccount } from './api'
import { cleanUsername } from './github'
import { StepFrame, type StepProps } from './StepForms'

export const GITHUB_SIGNUP_URL = 'https://github.com/signup'

/** API codes that are about what was typed: shown next to the field, not as a failed save. */
const FIELD_CODES = new Set([
  'github_username_invalid',
  'github_username_not_found',
  'github_account_taken',
  'github_account_changed',
])

function sameName(a: string, b: string | undefined): boolean {
  const clean = (s: string) => cleanUsername(s).toLowerCase()
  return b !== undefined && clean(a) === clean(b)
}

/** How long typing has to pause before we check a name with GitHub (audit E-11). */
export const CHECK_DELAY_MS = 800

/** What GitHub accepts: letters, digits and single hyphens, up to 39, no hyphen at either end. */
const WELL_FORMED = /^[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}$/

type SaveResult = 'saved' | 'notice' | 'field' | 'problem'

/**
 * The GitHub username step (INT-02). Builders need one, so they can be invited to the team's
 * repository; participants may skip it. Once a well-formed name has sat unchanged for a moment,
 * it is checked with GitHub (by saving it: the API checks before it keeps it), so "Is this you?"
 * or "doesn't exist" shows while you are still on the field (audit E-11). Continue saves too,
 * without asking twice. If GitHub can't answer, the name is saved unchecked and we say so
 * honestly, with a way to check again later.
 */
export function GitHubStep({ teamId, intake, onNext, onBack }: StepProps) {
  const client = useQueryClient()
  const saved = intake.answers.github ?? null
  const builder = intake.is_builder
  const [value, setValue] = useState(saved?.username ?? '')
  const [error, setError] = useState<string | undefined>()
  const [notice, setNotice] = useState<string | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const [checking, setChecking] = useState(false)
  /** The background check in flight, so Continue can wait for it instead of asking again. */
  const inFlight = useRef<{ name: string; result: Promise<SaveResult> } | null>(null)
  /** The last name GitHub refused, so Continue doesn't ask again about the same one. */
  const refused = useRef<{ name: string; message: string } | null>(null)
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null)

  /**
   * Save `username` (null clears it). `confirmId` is the account the member just recognised
   * ("Is this you?"). `quiet` is the background check: the buttons stay as they are.
   */
  const save = async (
    username: string | null,
    { confirmId, quiet = false }: { confirmId?: number; quiet?: boolean } = {},
  ): Promise<SaveResult> => {
    setProblem(null)
    setNotice(null)
    if (quiet) setChecking(true)
    else setPending(true)
    try {
      const result = await saveIntake(client, teamId, {
        github_username: username,
        ...(confirmId === undefined ? {} : { github_confirm_user_id: confirmId }),
      })
      if (result.github_notice) {
        setNotice(result.github_notice.message)
        return 'notice'
      }
      return 'saved'
    } catch (caught) {
      if (caught instanceof ApiError && FIELD_CODES.has(caught.code)) {
        setError(caught.message)
        if (username) refused.current = { name: username, message: caught.message }
        return 'field'
      }
      setProblem(errorMessage(caught))
      return 'problem'
    } finally {
      if (quiet) setChecking(false)
      else setPending(false)
    }
  }

  // Check a well-formed, changed name once typing pauses.
  useEffect(() => {
    if (timer.current) clearTimeout(timer.current)
    const name = cleanUsername(value)
    if (!name || !WELL_FORMED.test(name) || sameName(name, saved?.username)) return
    if (refused.current && sameName(name, refused.current.name)) return
    timer.current = setTimeout(() => {
      timer.current = null
      const result = save(name, { quiet: true })
      inFlight.current = { name, result }
      void result.finally(() => {
        if (inFlight.current?.result === result) inFlight.current = null
      })
    }, CHECK_DELAY_MS)
    return () => {
      if (timer.current) clearTimeout(timer.current)
    }
    // `save` and `saved` change with every answer; the name typed is what matters.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value])

  const submit = async () => {
    if (timer.current) {
      clearTimeout(timer.current)
      timer.current = null
    }
    const typed = cleanUsername(value)
    if (!typed) {
      if (builder) {
        setError(
          'Add your GitHub username. If you don’t have an account yet, create a free one first.',
        )
        return
      }
      setError(undefined)
      if (!saved || (await save(null)) === 'saved') onNext()
      return
    }
    // A check of this very name is under way: its answer is Continue's answer.
    const running = inFlight.current
    if (running && sameName(typed, running.name)) {
      if ((await running.result) === 'saved') onNext()
      return
    }
    if (refused.current && sameName(typed, refused.current.name)) {
      setError(refused.current.message)
      return
    }
    setError(undefined)
    // Unchanged: nothing to save. An unchecked name doesn't hold anyone up; "Check again" is
    // there for it.
    if (sameName(typed, saved?.username)) {
      onNext()
      return
    }
    if ((await save(typed)) === 'saved') onNext()
  }

  const showSaved = saved !== null && sameName(cleanUsername(value), saved.username) && !error

  return (
    <StepFrame
      pending={pending}
      problem={problem}
      onBack={onBack}
      submitLabel={!builder && !value.trim() ? 'Skip this step' : 'Continue'}
      onSubmit={() => void submit()}
    >
      <div className="grid gap-2 text-sm">
        <h3 className="type-h4">Why we need this</h3>
        <p>
          Your team saves its code in one shared place on GitHub, called a repository. When your
          team creates it, we use your username to invite you, so you can save your work there with
          everyone else.
        </p>
        {!builder && (
          <p className="text-muted-foreground">
            You’re joining as a participant, so this is optional. Add it if you’d like to see or
            change your team’s code. You can skip this step.
          </p>
        )}
      </div>
      <div className="grid gap-3">
        <FormField
          label={
            <>
              Your GitHub username
              {!builder && <span className="font-normal text-muted-foreground"> (optional)</span>}
            </>
          }
          description="The name in your GitHub profile address, github.com/your-name. You can find yours at github.com/settings/profile."
          error={error}
        >
          <Input
            value={value}
            autoComplete="username"
            autoCapitalize="none"
            spellCheck={false}
            maxLength={200}
            aria-required={builder || undefined}
            onChange={(e) => {
              setValue(e.target.value)
              setError(undefined)
              setNotice(null)
            }}
          />
        </FormField>
        <p role="status" className="text-sm text-muted-foreground empty:hidden">
          {checking ? 'Checking with GitHub…' : ''}
        </p>
        {notice && (
          <Alert variant="warning" role="status">
            <AlertTitle>We couldn’t check your username with GitHub yet.</AlertTitle>
            <AlertDescription>
              <p>{notice}</p>
            </AlertDescription>
          </Alert>
        )}
        {showSaved && !notice && !checking && (
          <SavedAccount
            account={saved}
            pending={pending}
            onCheckAgain={() => void save(saved.username)}
            onConfirm={(id) => void save(saved.username, { confirmId: id })}
          />
        )}
      </div>
      <p className="text-sm">
        No GitHub account yet?{' '}
        <a href={GITHUB_SIGNUP_URL} target="_blank" rel="noreferrer" className={linkClass}>
          Create a free GitHub account
          <ExternalLinkIcon className="ml-1 inline size-3.5 align-baseline" aria-hidden="true" />
          <span className="sr-only"> (opens in a new tab)</span>
        </a>
        , then come back and add your username here.
      </p>
    </StepFrame>
  )
}

/**
 * The account we have on file: verified (with the avatar), found by GitHub and waiting for the
 * member to say it's theirs, or not checked yet.
 */
function SavedAccount({
  account,
  pending,
  onCheckAgain,
  onConfirm,
}: {
  account: GitHubAccount
  pending: boolean
  onCheckAgain: () => void
  onConfirm: (id: number) => void
}) {
  const candidate = account.state === 'pending_confirmation' ? account.user_id : null
  if (candidate !== null) {
    return (
      <div className="grid gap-3 rounded-lg border bg-card p-4">
        <h3 className="font-semibold">Is this your GitHub account?</h3>
        <div className="flex items-center gap-3">
          <GitHubAvatar account={account} />
          <p>
            <strong>{account.username}</strong>
          </p>
        </div>
        <p className="text-sm text-muted-foreground">
          We found this account on GitHub. If it isn’t yours, change the username above.
        </p>
        <div>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => {
              onConfirm(candidate)
            }}
            busy={pending}
          >
            {pending ? 'Checking…' : 'Yes, that’s me'}
          </Button>
        </div>
      </div>
    )
  }
  if (account.verified) {
    return (
      <div className="flex items-center gap-3 rounded-lg border bg-card p-3" role="status">
        <GitHubAvatar account={account} />
        <p className="flex items-center gap-2">
          <CircleCheckIcon className="size-4 shrink-0" aria-hidden="true" />
          <span>
            GitHub found <strong>{account.username}</strong>.
          </span>
        </p>
      </div>
    )
  }
  return (
    <Alert variant="info">
      <AlertTitle>We haven’t been able to check {account.username} with GitHub yet.</AlertTitle>
      <AlertDescription>
        <p>It’s saved, so you can carry on. Check it again when you have a moment.</p>
        <div>
          <Button type="button" variant="outline" size="sm" onClick={onCheckAgain} busy={pending}>
            {pending ? 'Checking…' : 'Check again'}
          </Button>
        </div>
      </AlertDescription>
    </Alert>
  )
}

/** The account's GitHub picture. Decorative (the username is always next to it). */
export function GitHubAvatar({ account, size = 40 }: { account: GitHubAccount; size?: number }) {
  const [broken, setBroken] = useState(false)
  if (!account.avatar_url || broken) return null
  return (
    <img
      src={account.avatar_url}
      alt=""
      width={size}
      height={size}
      className="shrink-0 rounded-full border"
      referrerPolicy="no-referrer"
      onError={() => {
        setBroken(true)
      }}
    />
  )
}
