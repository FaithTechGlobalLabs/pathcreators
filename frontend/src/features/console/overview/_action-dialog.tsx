import {
  useContext,
  useState,
  type ComponentType,
  type ReactNode,
  type SyntheticEvent,
} from 'react'

import { Alert } from '../../../components/ui/alert'
import { Button } from '../../../components/ui/button'
import type { ButtonVariantProps } from '../../../components/ui/button-variants'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '../../../components/ui/dialog'
import { FormField } from '../../../components/ui/form-field'
import { Input } from '../../../components/ui/input'
import { Textarea } from '../../../components/ui/textarea'
import { ActionStatusContext } from './_action-status'
import { actionErrorMessage, fieldErrors } from './_actions-api'

export interface ReasonConfig {
  label: string
  help: string
  required?: boolean
  min?: number
  max: number
}

export type FieldErrors = Readonly<Record<string, string>>
/** What the dialog's own inputs hold (a repository name, a part, the quota form...). */
export type Values = Readonly<Record<string, unknown>>

export interface FieldsProps {
  errors: FieldErrors
  values: Values
  set: (changes: Record<string, unknown>) => void
}

/** Everything a confirmation needs; it lives in the dialog host, not in the button. */
export interface ActionDialogConfig {
  title: string
  description: ReactNode | ((values: Values) => ReactNode)
  reason?: ReasonConfig
  /** Extra inputs. A component, so it may load what it needs; its values live in the dialog. */
  Fields?: ComponentType<FieldsProps>
  /** The inputs' starting values, worked out when the dialog opens. */
  initial?: () => Record<string, unknown>
  /** Check the inputs before sending: problems by field (`form` for the whole request). */
  validate?: (values: Values) => FieldErrors | undefined
  confirmLabel: string
  pendingLabel: string
  destructive?: boolean
  /** What else this changes, in a tinted box: "6 builders on Lamplight lose AI…" (C-09). */
  impact?: ReactNode
  /** Type-to-confirm: the button stays disabled until this name is typed (C-09). */
  confirmText?: string
  /** Do it. Throwing keeps the dialog open with the problem shown. */
  onConfirm: (reason: string, values: Values) => Promise<unknown>
}

export interface HostedDialog {
  /** The trigger's accessible name: where focus goes back to when the dialog closes. */
  id: string
  trigger: HTMLElement | null
  config: ActionDialogConfig
}

/**
 * Every console action asks first (OPS-02). This is the button: it opens the confirmation in
 * the console's dialog host (`ActionStatusProvider`), so the dialog stays open while the request
 * runs even when the optimistic change hides or moves this button (approving a team removes its
 * "Approve"), and still shows the API's words if it refuses.
 */
export function ActionDialog({
  label,
  accessibleLabel,
  icon,
  variant = 'outline',
  disabled = false,
  ...config
}: ActionDialogConfig & {
  /** The visible button text, e.g. "Approve". */
  label: string
  /** The full name for screen readers, starting with `label` ("Approve Lamplight"). */
  accessibleLabel?: string
  icon?: ReactNode
  variant?: ButtonVariantProps['variant']
  disabled?: boolean
}) {
  const host = useContext(ActionStatusContext)
  const id = accessibleLabel ?? label
  return (
    <Button
      variant={variant}
      size="sm"
      aria-label={accessibleLabel}
      aria-haspopup="dialog"
      data-action-trigger={id}
      disabled={disabled || !host}
      onClick={(e) => {
        host?.openDialog({ id, trigger: e.currentTarget, config })
      }}
    >
      {icon}
      {label}
    </Button>
  )
}

/** One action, ready for a button or a menu item: its names and its confirmation. */
export interface ActionDef {
  /** The visible text, e.g. "Approve". */
  label: string
  /** The full name for screen readers, starting with `label` ("Approve Lamplight"). */
  accessibleLabel?: string
  icon?: ReactNode
  variant?: ButtonVariantProps['variant']
  disabled?: boolean
  config: ActionDialogConfig
}

/** The button for an `ActionDef`: opens its confirmation in the console's dialog host. */
export function ActionButton({ action }: { action: ActionDef }) {
  const { config, ...button } = action
  return <ActionDialog {...button} {...config} />
}

/** Focus the button that opened the dialog, or its replacement if it was re-rendered. */
function focusTrigger(dialog: HostedDialog) {
  const target = dialog.trigger?.isConnected
    ? dialog.trigger
    : Array.from(document.querySelectorAll<HTMLElement>('[data-action-trigger]')).find(
        (el) => el.dataset.actionTrigger === dialog.id,
      )
  target?.focus()
}

/** One open confirmation, rendered by the host. Can't be closed while its request runs. */
export function HostedActionDialog({
  dialog,
  onClosed,
}: {
  dialog: HostedDialog
  onClosed: () => void
}) {
  const { config } = dialog
  const [values, setValues] = useState<Values>(() => config.initial?.() ?? {})
  const [text, setText] = useState('')
  const [pending, setPending] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const [errors, setErrors] = useState<FieldErrors>({})
  const [typed, setTyped] = useState('')
  const typedOk = config.confirmText === undefined || typed.trim() === config.confirmText
  const reason = config.reason
  const Fields = config.Fields

  const close = () => {
    if (!pending) onClosed()
  }

  const reasonProblem = (): string | undefined => {
    if (!reason) return undefined
    const length = text.trim().length
    if (reason.required && length === 0) return `Give a reason: ${reason.help.toLowerCase()}`
    if (reason.min && length > 0 && length < reason.min) {
      return `Write at least ${String(reason.min)} characters, so the reason is clear.`
    }
    if (length > reason.max) return `Keep it to ${String(reason.max)} characters or fewer.`
    return undefined
  }

  const submit = async (e: SyntheticEvent) => {
    e.preventDefault()
    if (pending || !typedOk) return
    const found: Record<string, string> = { ...config.validate?.(values) }
    const why = reasonProblem()
    if (why) found.reason = why
    if (Object.keys(found).length > 0) {
      setProblem(found.form ?? null)
      setErrors(found)
      return
    }
    setPending(true)
    setProblem(null)
    setErrors({})
    let ok = false
    try {
      await config.onConfirm(text.trim(), values)
      ok = true
    } catch (error) {
      const message = actionErrorMessage(error)
      const byField = fieldErrors(error)
      // Said once: next to its field, or above the buttons when it belongs to no field (#34).
      setProblem(Object.values(byField).includes(message) ? null : message)
      setErrors(byField)
    } finally {
      setPending(false)
    }
    if (ok) onClosed()
  }

  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open) close()
      }}
    >
      <DialogContent
        className="max-h-[90vh] overflow-y-auto"
        onCloseAutoFocus={(e) => {
          e.preventDefault()
          focusTrigger(dialog)
        }}
        onEscapeKeyDown={(e) => {
          if (pending) e.preventDefault()
        }}
        onInteractOutside={(e) => {
          if (pending) e.preventDefault()
        }}
      >
        <form
          noValidate
          className="grid gap-4"
          aria-busy={pending}
          onSubmit={(e) => {
            void submit(e)
          }}
        >
          <DialogHeader>
            <DialogTitle>{config.title}</DialogTitle>
            <DialogDescription>
              {typeof config.description === 'function'
                ? config.description(values)
                : config.description}
            </DialogDescription>
          </DialogHeader>
          {config.impact && (
            <Alert variant={config.destructive ? 'destructive' : 'warning'} icon>
              <div className="col-start-2">{config.impact}</div>
            </Alert>
          )}
          {Fields && (
            <Fields
              errors={errors}
              values={values}
              set={(changes) => {
                setValues((current) => ({ ...current, ...changes }))
                // A changed value is checked again on the next try: its error goes now (#34).
                setErrors((current): FieldErrors =>
                  current.reason === undefined ? {} : { reason: current.reason },
                )
                setProblem(null)
              }}
            />
          )}
          {reason && (
            <FormField
              label={reason.label}
              description={reason.help}
              required={reason.required}
              error={errors.reason}
            >
              <Textarea
                value={text}
                rows={3}
                maxLength={reason.max * 2}
                onChange={(e) => {
                  setText(e.target.value)
                  if (errors.reason) setErrors((current) => without(current, 'reason'))
                }}
              />
            </FormField>
          )}
          {config.confirmText !== undefined && (
            <FormField
              label={
                <>
                  Type <span className="font-mono font-semibold">{config.confirmText}</span> to
                  confirm
                </>
              }
            >
              <Input
                value={typed}
                autoComplete="off"
                spellCheck={false}
                onChange={(e) => {
                  setTyped(e.target.value)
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
            <Button type="button" variant="outline" disabled={pending} onClick={close}>
              Cancel
            </Button>
            <Button
              type="submit"
              variant={config.destructive ? 'destructive' : 'default'}
              busy={pending}
              disabled={!typedOk}
            >
              {pending ? config.pendingLabel : config.confirmLabel}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

/** `errors` without `key`. */
function without(errors: FieldErrors, key: string): FieldErrors {
  return Object.fromEntries(Object.entries(errors).filter(([k]) => k !== key))
}
