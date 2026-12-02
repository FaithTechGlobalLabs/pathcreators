import { useState, type ReactNode } from 'react'

import { Alert } from './alert'
import { Button } from './button'
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from './dialog'
import { FormField } from './form-field'
import { Input } from './input'

/** The API's own message when it has one (it is written for people), else a plain fallback. */
function defaultErrorMessage(error: unknown): string {
  if (error instanceof Error && 'code' in error && error.message) return error.message
  if (error instanceof TypeError) {
    return "We couldn't reach PathCreators. Check your internet connection, then try again."
  }
  return "This didn't work. Try again in a minute."
}

interface ConfirmProps {
  title: string
  /** What will change, in plain words. */
  description: ReactNode
  /** Optional details under the description (a summary list, a form field...). */
  children?: ReactNode
  /**
   * What else this changes or breaks, shown as a tinted warning box (red when `destructive`):
   * "3 teammates lose access to the repository."
   */
  impact?: ReactNode
  /**
   * Type-to-confirm for changes that can't be undone: the confirm button stays disabled until
   * this exact text (a team or event name) is typed.
   */
  confirmText?: string
  confirmLabel: string
  pendingLabel: string
  destructive?: boolean
  /** Throw to keep the dialog open; the message is shown inside it. */
  onConfirm: () => Promise<unknown>
  /** Disable the confirm button (for example until a field is filled). */
  canConfirm?: boolean
  /** Called whenever the dialog closes (confirmed or cancelled): clear secrets here. */
  onClose?: () => void
  /** Plain words for a failure shown inside the dialog (default: the API's message). */
  describeError?: (error: unknown) => string
}

/**
 * Confirm a change before it is made (OPS-02, E12.S4): the dialog says what will happen, and
 * stays open with the problem in plain words if the change fails, so nothing is lost.
 * `ConfirmDialog` is controlled (open it from a form's submit); `ConfirmButton` brings its
 * own trigger button.
 */
export function ConfirmDialog({
  open,
  onOpenChange,
  onClose,
  ...props
}: ConfirmProps & { open: boolean; onOpenChange: (open: boolean) => void }) {
  const change = (next: boolean) => {
    onOpenChange(next)
    if (!next) onClose?.()
  }
  return (
    <Dialog open={open} onOpenChange={change}>
      {open && (
        <ConfirmContent
          {...props}
          onDone={() => {
            change(false)
          }}
        />
      )}
    </Dialog>
  )
}

function ConfirmContent({
  title,
  description,
  children,
  impact,
  confirmText,
  confirmLabel,
  pendingLabel,
  destructive = false,
  onConfirm,
  canConfirm = true,
  describeError = defaultErrorMessage,
  onDone,
}: Omit<ConfirmProps, 'onClose'> & { onDone: () => void }) {
  const [pending, setPending] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const [typed, setTyped] = useState('')
  const typedOk = confirmText === undefined || typed.trim() === confirmText

  const confirm = async () => {
    setPending(true)
    setProblem(null)
    try {
      await onConfirm()
      onDone()
    } catch (error) {
      setProblem(describeError(error))
    } finally {
      setPending(false)
    }
  }

  return (
    <DialogContent>
      <DialogHeader>
        <DialogTitle>{title}</DialogTitle>
        <DialogDescription>{description}</DialogDescription>
      </DialogHeader>
      {impact && (
        <Alert variant={destructive ? 'destructive' : 'warning'} icon>
          <div className="col-start-2">{impact}</div>
        </Alert>
      )}
      {children}
      {confirmText !== undefined && (
        <FormField
          label={
            <>
              Type <span className="font-mono font-semibold">{confirmText}</span> to confirm
            </>
          }
        >
          <Input
            value={typed}
            autoComplete="off"
            spellCheck={false}
            onChange={(event) => {
              setTyped(event.target.value)
            }}
          />
        </FormField>
      )}
      {problem && (
        <p role="alert" className="text-sm font-medium text-destructive">
          {problem}
        </p>
      )}
      <DialogFooter>
        <DialogClose asChild>
          <Button variant="outline">Cancel</Button>
        </DialogClose>
        <Button
          variant={destructive ? 'destructive' : 'default'}
          busy={pending}
          disabled={!canConfirm || !typedOk}
          onClick={() => void confirm()}
        >
          {pending ? pendingLabel : confirmLabel}
        </Button>
      </DialogFooter>
    </DialogContent>
  )
}

/** A small button that opens a `ConfirmDialog`. */
export function ConfirmButton({
  label,
  accessibleLabel,
  variant = 'outline',
  disabled = false,
  onClose,
  ...props
}: ConfirmProps & {
  label: string
  /** The full name for screen readers, starting with `label`. */
  accessibleLabel: string
  variant?: 'outline' | 'destructive' | 'default'
  disabled?: boolean
}) {
  const [open, setOpen] = useState(false)
  const change = (next: boolean) => {
    setOpen(next)
    if (!next) onClose?.()
  }
  return (
    <Dialog open={open} onOpenChange={change}>
      <DialogTrigger asChild>
        <Button variant={variant} size="sm" aria-label={accessibleLabel} disabled={disabled}>
          {label}
        </Button>
      </DialogTrigger>
      {open && (
        <ConfirmContent
          {...props}
          onDone={() => {
            change(false)
          }}
        />
      )}
    </Dialog>
  )
}
