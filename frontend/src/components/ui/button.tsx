import { LoaderCircleIcon } from 'lucide-react'
import { Slot } from 'radix-ui'
import type { ComponentProps, MouseEvent } from 'react'

import { cn } from '../cn'
import { buttonVariants, type ButtonVariantProps } from './button-variants'

export type ButtonProps = ComponentProps<'button'> &
  ButtonVariantProps & {
    /** Render the child element (a link, say) with button styles instead of a <button>. */
    asChild?: boolean
    /**
     * Working on it (saving, sending): looks disabled and ignores presses, but keeps keyboard
     * focus. A truly `disabled` button drops focus to the page, so after a failed save a
     * keyboard or screen-reader user would have to start again from the top (WCAG 2.4.3).
     * Use it instead of `disabled` while a press is being handled.
     */
    busy?: boolean
  }

export function Button({
  className,
  variant,
  size,
  asChild = false,
  type,
  busy = false,
  onClick,
  ...props
}: ButtonProps) {
  const classes = cn(buttonVariants({ variant, size }), className)
  const busyProps = busy
    ? {
        'aria-disabled': true as const,
        onClick: (event: MouseEvent<HTMLButtonElement>) => {
          // Also stops a submit button sending its form (Enter in a field clicks it).
          event.preventDefault()
        },
      }
    : { onClick }
  if (asChild) return <Slot.Root data-slot="button" className={classes} {...props} {...busyProps} />
  const { children, ...rest } = props
  return (
    <button
      data-slot="button"
      data-busy={busy || undefined}
      type={type ?? 'button'}
      className={classes}
      {...rest}
      {...busyProps}
    >
      {/* A spinner while busy; the label (e.g. "Saving…") still names the button. */}
      {busy && <LoaderCircleIcon aria-hidden="true" className="animate-spin" />}
      {children}
    </button>
  )
}
