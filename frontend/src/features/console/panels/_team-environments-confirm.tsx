import { useState, type ReactNode } from 'react'

import { Button } from '../../../components/ui/button'
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '../../../components/ui/dialog'
import { errorMessage } from './_team-environments-api'

/**
 * A small button that asks first, for console actions that re-run or change something. The
 * dialog stays open and shows the problem in plain words if the action fails.
 */
export function ConfirmAction({
  label,
  accessibleLabel,
  title,
  description,
  confirmLabel,
  pendingLabel,
  onConfirm,
  disabled = false,
}: {
  /** The visible button text, e.g. "Re-provision". */
  label: string
  /** The full name for screen readers, starting with `label` (e.g. "Re-provision Database for Lumen"). */
  accessibleLabel: string
  title: string
  description: ReactNode
  confirmLabel: string
  pendingLabel: string
  onConfirm: () => Promise<unknown>
  disabled?: boolean
}) {
  const [open, setOpen] = useState(false)
  const [pending, setPending] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)

  const confirm = async () => {
    setPending(true)
    setProblem(null)
    try {
      await onConfirm()
      setOpen(false)
    } catch (error) {
      setProblem(errorMessage(error))
    } finally {
      setPending(false)
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        setOpen(next)
        if (!next) setProblem(null)
      }}
    >
      <DialogTrigger asChild>
        <Button variant="outline" size="sm" aria-label={accessibleLabel} disabled={disabled}>
          {label}
        </Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{description}</DialogDescription>
        </DialogHeader>
        {problem && (
          <p role="alert" className="text-sm font-medium text-destructive">
            {problem}
          </p>
        )}
        <DialogFooter>
          <DialogClose asChild>
            <Button variant="outline">Cancel</Button>
          </DialogClose>
          <Button disabled={pending} onClick={() => void confirm()}>
            {pending ? pendingLabel : confirmLabel}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
