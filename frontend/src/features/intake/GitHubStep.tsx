import { useQueryClient } from '@tanstack/react-query'
import { CircleCheckIcon, ExternalLinkIcon } from 'lucide-react'
import { useState } from 'react'

import { ApiError } from '../../app/auth/session'
import { Alert, AlertDescription, AlertTitle } from '../../components/ui/alert'
import { Button } from '../../components/ui/button'
import { FormField } from '../../components/ui/form-field'
import { Input } from '../../components/ui/input'
import { linkClass } from '../teams/format'
import { errorMessage, saveIntake, type GitHubAccount } from './api'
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
  const clean = (s: string) => s.trim().replace(/^@/, '').toLowerCase()
  return b !== undefined && clean(a) === clean(b)
}

/**
 * The GitHub username step (INT-02). Builders need one, so they can be invited to the team's
 * repository; participants may skip it. GitHub checks the name when it is saved: a name that
 * doesn't exist stays on this step with the reason next to the field. If GitHub can't answer,
 * the name is saved unchecked and we say so honestly, with a way to check again later.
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

  /**
   * Save `username` (null clears it). `confirmId` is the account the member just recognised
   * ("Is this you?"). Returns true if the member can move on.
   */
  const save = async (username: string | null, confirmId?: number): Promise<boolean> => {
    setProblem(null)
    setNotice(null)
    setPending(true)
    try {
      const result = await saveIntake(client, teamId, {
        github_username: username,
        ...(confirmId === undefined ? {} : { github_confirm_user_id: confirmId }),
      })
      setPending(false)
      if (result.github_notice) {
        setNotice(result.github_notice.message)
        return false
      }
      return true
    } catch (caught) {
      setPending(false)
      if (caught instanceof ApiError && FIELD_CODES.has(caught.code)) {
        setError(caught.message)
      } else {
        setProblem(errorMessage(caught))
      }
      return false
    }
  }

  const submit = async () => {
    const typed = value.trim()
    if (!typed) {
      if (builder) {
        setError(
          'Add your GitHub username. If you don’t have an account yet, create a free one first.',
        )
        return
      }
      setError(undefined)
      if (!saved || (await save(null))) onNext()
      return
    }
    setError(undefined)
    // Unchanged: nothing to save. An unchecked name doesn't hold anyone up; "Check again" is
    // there for it.
    if (sameName(typed, saved?.username)) {
      onNext()
      return
    }
    if (await save(typed)) onNext()
  }

  const showSaved = saved !== null && sameName(value, saved.username) && !error

  return (
    <StepFrame
      pending={pending}
      problem={problem}
      onBack={onBack}
      submitLabel={!builder && !value.trim() ? 'Skip this step' : 'Save and continue'}
      onSubmit={() => void submit()}
    >
      <div className="grid gap-2">
        <h3 className="font-semibold">Why we need this</h3>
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
      <FormField
        label="Your GitHub username"
        description="For example maya-builds. You can find yours at github.com/settings/profile."
        required={builder}
        error={error}
      >
        <Input
          value={value}
          autoComplete="username"
          autoCapitalize="none"
          spellCheck={false}
          maxLength={200}
          onChange={(e) => {
            setValue(e.target.value)
            setError(undefined)
            setNotice(null)
          }}
        />
      </FormField>
      <p className="text-sm">
        No GitHub account yet?{' '}
        <a href={GITHUB_SIGNUP_URL} target="_blank" rel="noreferrer" className={linkClass}>
          Create a free GitHub account
          <ExternalLinkIcon className="ml-1 inline size-3.5 align-baseline" aria-hidden="true" />
          <span className="sr-only"> (opens in a new tab)</span>
        </a>
        , then come back and add your username here.
      </p>
      {notice && (
        <Alert variant="warning" role="status">
          <AlertTitle>We couldn’t check your username with GitHub yet.</AlertTitle>
          <AlertDescription>
            <p>{notice}</p>
          </AlertDescription>
        </Alert>
      )}
      {showSaved && !notice && (
        <SavedAccount
          account={saved}
          pending={pending}
          onCheckAgain={() => void save(saved.username)}
          onConfirm={(id) => void save(saved.username, id)}
        />
      )}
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
            disabled={pending}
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
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={onCheckAgain}
            disabled={pending}
          >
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
