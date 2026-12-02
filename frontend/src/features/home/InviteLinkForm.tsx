import { LinkIcon } from 'lucide-react'
import { useState, type SubmitEvent } from 'react'
import { useNavigate } from 'react-router'

import { Button } from '../../components/ui/button'
import { FormField } from '../../components/ui/form-field'
import { Input } from '../../components/ui/input'
import { inviteDestination } from './invite-link'

/**
 * "Got an invite link? Open it": paste the link from the email or message and go to it. Most
 * people just click the link; this is for a link that arrived somewhere else (a chat, a phone).
 */
export function InviteLinkForm({ headingLevel = 3 }: { headingLevel?: 2 | 3 } = {}) {
  const Heading = headingLevel === 2 ? 'h2' : 'h3'
  const navigate = useNavigate()
  const [value, setValue] = useState('')
  const [error, setError] = useState<string | null>(null)

  const submit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault()
    const destination = inviteDestination(value)
    if (!destination) {
      setError(
        'That isn’t a PathCreators invite link. Copy the whole link from your invite, starting with https://',
      )
      return
    }
    void navigate(destination)
  }

  return (
    <form
      id="invite-link"
      noValidate
      onSubmit={submit}
      aria-labelledby="invite-link-title"
      className="grid scroll-mt-24 content-start gap-4 rounded-lg border bg-background p-5 sm:p-6"
    >
      <div className="grid gap-1">
        <Heading id="invite-link-title" className="type-h3 flex items-center gap-2 text-foreground">
          <LinkIcon aria-hidden="true" className="size-4 text-muted-foreground" />
          Got an invite link?
        </Heading>
        <p className="text-sm text-muted-foreground">
          Clicking the link in your invite or from your team leader works best. If it came some
          other way, paste it here.
        </p>
      </div>
      <FormField label="Invite link" error={error ?? undefined}>
        <Input
          type="url"
          inputMode="url"
          autoComplete="off"
          spellCheck={false}
          placeholder="https://…"
          value={value}
          onChange={(event) => {
            setValue(event.target.value)
            if (error) setError(null)
          }}
        />
      </FormField>
      <div>
        <Button type="submit" variant="secondary" className="w-full sm:w-auto">
          Open invite link
        </Button>
      </div>
    </form>
  )
}
