import { CheckIcon, CopyIcon } from 'lucide-react'
import { useEffect, useState, type ComponentProps, type ReactNode } from 'react'

import { cn } from '../cn'
import { Button } from './button'
import { copyText } from './clipboard'
import { toast } from './toast'

export type CopyButtonProps = Omit<ComponentProps<typeof Button>, 'onClick' | 'value'> & {
  /** The text to copy. */
  value: string
  /** The button's name, e.g. "Copy invite link" (icon-only buttons still get it as aria-label). */
  label?: string
  /** What the toast says on success (default "Copied to clipboard"). */
  copiedMessage?: ReactNode
  /** Show the label next to the icon instead of an icon-only button. */
  showLabel?: boolean
}

/**
 * Copies `value` and confirms with a toast (read out politely) and a check mark for 2 seconds.
 * If the clipboard is blocked, an error toast says to copy it by hand.
 */
export function CopyButton({
  value,
  label = 'Copy',
  copiedMessage = 'Copied to clipboard',
  showLabel = false,
  variant = 'ghost',
  size,
  className,
  ...props
}: CopyButtonProps) {
  const [copied, setCopied] = useState(false)
  useEffect(() => {
    if (!copied) return
    const timer = setTimeout(() => {
      setCopied(false)
    }, 2000)
    return () => {
      clearTimeout(timer)
    }
  }, [copied])

  const Icon = copied ? CheckIcon : CopyIcon
  return (
    <Button
      variant={variant}
      size={size ?? (showLabel ? 'sm' : 'icon-sm')}
      aria-label={showLabel ? undefined : label}
      data-copied={copied || undefined}
      className={cn('text-muted-foreground hover:text-foreground', className)}
      onClick={() => {
        void copyText(value).then((ok) => {
          if (ok) {
            setCopied(true)
            toast.success(copiedMessage)
          } else {
            toast.error("We couldn't copy that. Select the text and copy it yourself.")
          }
        })
      }}
      {...props}
    >
      <Icon aria-hidden="true" className={cn(copied && 'text-success-subtle-foreground')} />
      {showLabel && label}
    </Button>
  )
}

/**
 * A read-only value to copy: an invite URL, a command, a repository name. Monospace, truncated
 * with the whole value in a focusable, selectable field, and a copy button.
 */
export function CopyField({
  value,
  label,
  copyLabel,
  copiedMessage,
  mono = true,
  className,
}: {
  value: string
  /** The field's accessible name ("Invite link"). Show a visible label next to it as well. */
  label: string
  /** The button's name; default "Copy <label>". */
  copyLabel?: string
  copiedMessage?: ReactNode
  mono?: boolean
  className?: string
}) {
  return (
    <div
      data-slot="copy-field"
      className={cn(
        'flex h-11 w-full min-w-0 items-center gap-1 rounded-md border border-input bg-subtle pr-1 pl-3 md:h-10',
        'focus-within:ring-2 focus-within:ring-ring focus-within:ring-offset-2 focus-within:ring-offset-background',
        className,
      )}
    >
      <input
        readOnly
        value={value}
        aria-label={label}
        onFocus={(event) => {
          event.currentTarget.select()
        }}
        className={cn(
          'min-w-0 flex-1 truncate bg-transparent text-foreground outline-hidden',
          mono ? 'font-mono text-[0.8125rem]' : 'text-sm',
        )}
      />
      <CopyButton
        value={value}
        label={copyLabel ?? `Copy ${label.charAt(0).toLowerCase()}${label.slice(1)}`}
        copiedMessage={copiedMessage}
      />
    </div>
  )
}
