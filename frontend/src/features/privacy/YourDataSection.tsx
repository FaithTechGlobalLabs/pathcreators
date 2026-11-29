import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type SubmitEvent } from 'react'
import { Link, useNavigate } from 'react-router'

import { Alert, AlertDescription, AlertTitle } from '../../components/ui/alert'
import { Button } from '../../components/ui/button'
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '../../components/ui/dialog'
import { FormField } from '../../components/ui/form-field'
import { Input } from '../../components/ui/input'
import {
  DELETION_CHECK_KEY,
  deleteMyAccount,
  errorMessage,
  exportMyData,
  fetchDeletionCheck,
  saveAsFile,
  sendDeletionCode,
} from './api'

/**
 * "Your data" on the account page (NFR-11): download everything PathCreators keeps about you,
 * or delete your account (confirmed with a code from your inbox). Deleting is refused, with what to do first, while you lead a team
 * that has other members or hold an admin or event-manager role.
 */
export function YourDataSection({ email }: { email: string }) {
  return (
    <section aria-labelledby="your-data-heading" className="space-y-8 border-t border-border pt-8">
      <h2 id="your-data-heading" className="text-lg font-semibold">
        Your data
      </h2>
      <DownloadData />
      <DeleteAccount email={email} />
    </section>
  )
}

function DownloadData() {
  const client = useQueryClient()
  const download = useMutation({
    mutationFn: () => exportMyData(client),
    onSuccess: (data) => {
      saveAsFile(data)
    },
  })
  return (
    <div className="space-y-3">
      <h3 className="font-semibold">Download your data</h3>
      <p className="text-sm text-muted-foreground">
        One file with everything PathCreators keeps about you: your account, your teams, your intake
        answers, your GitHub link and the activity log entries about you.
      </p>
      <div className="flex flex-wrap items-center gap-3">
        <Button
          variant="outline"
          disabled={download.isPending}
          onClick={() => {
            download.mutate()
          }}
        >
          {download.isPending ? 'Preparing your file…' : 'Download my data'}
        </Button>
        <p role="status" className="text-sm text-muted-foreground">
          {download.isSuccess ? 'Your file is downloading: pathcreators-my-data.json.' : ''}
        </p>
      </div>
      {download.isError && (
        <p role="alert" className="text-sm font-medium text-destructive">
          {errorMessage(download.error)}
        </p>
      )}
    </div>
  )
}

function DeleteAccount({ email }: { email: string }) {
  const check = useQuery({ queryKey: DELETION_CHECK_KEY, queryFn: fetchDeletionCheck })
  return (
    <div className="space-y-3">
      <h3 className="font-semibold">Leave PathCreators</h3>
      <p className="text-sm text-muted-foreground">
        This deletes your account, takes you off your teams and deletes your intake answers. It
        can&apos;t be undone. The activity log keeps what was done, pseudonymised: it names a
        &ldquo;Deleted account&rdquo; instead of you.
      </p>
      {check.isPending && <p className="text-sm text-muted-foreground">Checking your account…</p>}
      {check.isError && (
        <p role="alert" className="text-sm font-medium text-destructive">
          We couldn&apos;t check your account right now. Reload the page to try again.
        </p>
      )}
      {check.data && !check.data.can_delete && (
        <Alert variant="warning">
          <AlertTitle>Before you can delete your account</AlertTitle>
          <AlertDescription>
            <ul className="list-disc space-y-1 pl-5">
              {check.data.blockers.map((blocker) => (
                <li key={`${blocker.code}-${blocker.team_id ?? ''}`}>
                  {blocker.message}{' '}
                  {blocker.team_id && (
                    <Link to={`/teams/${blocker.team_id}`}>Open the team page</Link>
                  )}
                </li>
              ))}
            </ul>
          </AlertDescription>
        </Alert>
      )}
      {check.data?.can_delete && <DeleteDialog email={email} />}
    </div>
  )
}

function DeleteDialog({ email }: { email: string }) {
  const client = useQueryClient()
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  const [code, setCode] = useState('')
  const [problem, setProblem] = useState<string | null>(null)
  const send = useMutation({
    mutationFn: () => sendDeletionCode(client),
    onError: (error) => {
      setProblem(errorMessage(error))
    },
  })
  const remove = useMutation({
    mutationFn: () => deleteMyAccount(client, code.replace(/\s/g, '')),
    onSuccess: async () => {
      // The account and its session are gone: forget everything cached for it.
      client.clear()
      await navigate('/account-deleted', { replace: true })
    },
    onError: (error) => {
      setProblem(errorMessage(error))
    },
  })

  const submit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!/^\d{6}$/.test(code.replace(/\s/g, ''))) {
      setProblem('Type the 6-digit code from the email.')
      return
    }
    setProblem(null)
    remove.mutate()
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        setOpen(next)
        if (!next) {
          setCode('')
          setProblem(null)
          send.reset()
        }
      }}
    >
      <DialogTrigger asChild>
        <Button variant="destructive">Delete my account</Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Delete your account?</DialogTitle>
          <DialogDescription>
            Your account, your team memberships, your intake answers and your sign-ins on other
            computers go now. Your repository access ends within a minute. The activity log keeps
            what was done under &ldquo;Deleted account&rdquo; (pseudonymised). This can&apos;t be
            undone. Download your data first if you want a copy.
          </DialogDescription>
        </DialogHeader>
        {!send.isSuccess ? (
          <div className="space-y-4">
            <p className="text-sm">
              To be sure it&apos;s you, we&apos;ll email a 6-digit code to <strong>{email}</strong>.
            </p>
            {problem && (
              <p role="alert" className="text-sm font-medium text-destructive">
                {problem}
              </p>
            )}
            <DialogFooter>
              <DialogClose asChild>
                <Button type="button" variant="outline">
                  Keep my account
                </Button>
              </DialogClose>
              <Button
                type="button"
                variant="destructive"
                disabled={send.isPending}
                onClick={() => {
                  setProblem(null)
                  send.mutate()
                }}
              >
                {send.isPending ? 'Sending…' : 'Email me a code'}
              </Button>
            </DialogFooter>
          </div>
        ) : (
          <form noValidate onSubmit={submit} className="space-y-4">
            <FormField
              label="6-digit code"
              description={`We sent it to ${email}. It works once, for 15 minutes.`}
              error={problem}
            >
              <Input
                name="code"
                inputMode="numeric"
                autoComplete="one-time-code"
                maxLength={10}
                value={code}
                onChange={(event) => {
                  setCode(event.target.value)
                  setProblem(null)
                }}
              />
            </FormField>
            <DialogFooter>
              <DialogClose asChild>
                <Button type="button" variant="outline">
                  Keep my account
                </Button>
              </DialogClose>
              <Button type="submit" variant="destructive" disabled={remove.isPending}>
                {remove.isPending ? 'Deleting…' : 'Delete my account'}
              </Button>
            </DialogFooter>
          </form>
        )}
      </DialogContent>
    </Dialog>
  )
}
