import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { DownloadIcon } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router'

import { Alert, AlertDescription, AlertTitle } from '../../components/ui/alert'
import { Button } from '../../components/ui/button'
import { ConfirmDialog } from '../../components/ui/confirm-dialog'
import { FormField } from '../../components/ui/form-field'
import { OtpInput } from '../../components/ui/otp-input'
import { Skeleton } from '../../components/ui/skeleton'
import { toast } from '../../components/ui/toast'
import {
  DELETION_CHECK_KEY,
  deleteMyAccount,
  errorMessage,
  exportMyData,
  fetchDeletionCheck,
  saveAsFile,
  sendDeletionCode,
} from './api'
import { linkClass } from './styles'

const FILE_NAME = 'pathcreators-my-data.json'

/**
 * "Your data" on the account page (NFR-11): download everything PathCreators keeps about you,
 * as one file. Confirmed with a toast; an error stays next to the button.
 */
export function DownloadData() {
  const client = useQueryClient()
  const download = useMutation({
    mutationFn: () => exportMyData(client),
    onSuccess: (data) => {
      saveAsFile(data, FILE_NAME)
      toast.success('Your file is downloading', { description: FILE_NAME })
    },
  })
  return (
    <div className="grid gap-3">
      <p className="text-sm text-muted-foreground">
        One file with everything PathCreators keeps about you: your account, your teams, your intake
        answers, your GitHub link and the activity log entries about you.
      </p>
      <div>
        <Button
          variant="outline"
          busy={download.isPending}
          onClick={() => {
            download.mutate()
          }}
        >
          <DownloadIcon aria-hidden="true" />
          {download.isPending ? 'Preparing your file…' : 'Download my data'}
        </Button>
      </div>
      {download.isError && (
        <p role="alert" className="text-sm font-medium text-destructive">
          {errorMessage(download.error)}
        </p>
      )}
    </div>
  )
}

/**
 * The danger zone: delete your account (confirmed with a code from your inbox). Deleting is
 * refused, with what to do first, while you lead a team that has other members or hold an
 * admin or event-manager role.
 */
export function DeleteAccount({ email }: { email: string }) {
  const check = useQuery({ queryKey: DELETION_CHECK_KEY, queryFn: fetchDeletionCheck })
  return (
    <div className="grid gap-3">
      <p className="text-sm text-muted-foreground">
        This deletes your account, takes you off your teams and deletes your intake answers. It
        can&apos;t be undone. The activity log keeps what was done, pseudonymised: it names a
        &ldquo;Deleted account&rdquo; instead of you.
      </p>
      {check.isPending && (
        <div aria-busy="true">
          <p role="status" className="sr-only">
            Checking your account…
          </p>
          <Skeleton className="h-10 w-44 rounded-lg" />
        </div>
      )}
      {check.isError && (
        <p role="alert" className="text-sm font-medium text-destructive">
          We couldn&apos;t check your account right now. Reload the page to try again.
        </p>
      )}
      {check.data && !check.data.can_delete && (
        <Alert variant="warning" icon>
          <AlertTitle>Before you can delete your account</AlertTitle>
          <AlertDescription>
            <ul className="list-disc space-y-1 pl-5">
              {check.data.blockers.map((blocker) => (
                <li key={`${blocker.code}-${blocker.team_id ?? ''}`}>
                  {blocker.message}{' '}
                  {blocker.team_id && (
                    <Link to={`/teams/${blocker.team_id}`} className={linkClass}>
                      Open the team page
                    </Link>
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

/**
 * The confirm: what goes (impact), then a 6-digit code emailed to the account's address. Typing
 * that code is the type-to-confirm: it proves it's you and that you mean it, and the API
 * refuses the deletion without it.
 */
function DeleteDialog({ email }: { email: string }) {
  const client = useQueryClient()
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  const [code, setCode] = useState('')
  const [sendProblem, setSendProblem] = useState<string | null>(null)
  const send = useMutation({
    mutationFn: () => sendDeletionCode(client),
    onSuccess: () => {
      setSendProblem(null)
    },
    onError: (error) => {
      setSendProblem(errorMessage(error))
    },
  })

  return (
    <>
      <div>
        <Button
          variant="destructive"
          onClick={() => {
            setOpen(true)
          }}
        >
          Delete my account
        </Button>
      </div>
      <ConfirmDialog
        open={open}
        onOpenChange={setOpen}
        onClose={() => {
          setCode('')
          setSendProblem(null)
          send.reset()
        }}
        destructive
        title="Delete your account?"
        description={
          <>
            Download your data first if you want a copy. This can&apos;t be undone. To be sure
            it&apos;s you, we email a 6-digit code to <strong>{email}</strong>.
          </>
        }
        impact={
          <p>
            Your account, your team memberships, your intake answers and your sign-ins on other
            computers go now. Your repository access ends within a minute. The activity log keeps
            what was done under &ldquo;Deleted account&rdquo; (pseudonymised).
          </p>
        }
        confirmLabel="Delete my account"
        pendingLabel="Deleting…"
        canConfirm={send.isSuccess && code.length === 6}
        describeError={errorMessage}
        onConfirm={async () => {
          await deleteMyAccount(client, code)
          // The account and its session are gone: forget everything cached for it.
          client.clear()
          await navigate('/account-deleted', { replace: true })
        }}
      >
        {send.isSuccess ? (
          <FormField
            label="6-digit code"
            description={`We sent it to ${email}. It works once, for 15 minutes.`}
          >
            <OtpInput
              id="delete-code"
              name="code"
              label="6-digit code"
              value={code}
              autoFocus
              onChange={setCode}
            />
          </FormField>
        ) : (
          <div className="grid gap-2">
            <div>
              <Button
                variant="outline"
                busy={send.isPending}
                onClick={() => {
                  send.mutate()
                }}
              >
                {send.isPending ? 'Sending…' : 'Email me a code'}
              </Button>
            </div>
            {sendProblem && (
              <p role="alert" className="text-sm font-medium text-destructive">
                {sendProblem}
              </p>
            )}
          </div>
        )}
      </ConfirmDialog>
    </>
  )
}
