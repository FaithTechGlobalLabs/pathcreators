import { XIcon } from 'lucide-react'
import { Dialog as DialogPrimitive } from 'radix-ui'
import type { ComponentProps } from 'react'

import { useThemeScopeClass } from '../../theme/useTheme'
import { cn } from '../cn'
import { focusRing } from './styles'

export const Dialog = DialogPrimitive.Root
export const DialogTrigger = DialogPrimitive.Trigger
export const DialogClose = DialogPrimitive.Close

/**
 * A modal dialog (Radix): focus is trapped inside and returns to the trigger on close. It sits on
 * a dark scrim in both themes (e2). On phones it is a bottom sheet with left-aligned text; long
 * content scrolls and the `DialogFooter` stays pinned at the bottom, so the actions are always
 * in reach.
 */
export function DialogContent({
  className,
  children,
  closeLabel = 'Close',
  size = 'default',
  ...props
}: ComponentProps<typeof DialogPrimitive.Content> & {
  closeLabel?: string
  /** Width from `sm` up: `sm` 400px, `default` 512px, `lg` 640px. */
  size?: 'sm' | 'default' | 'lg'
}) {
  // Keep the theme of the ThemeScope the dialog was opened from (the portal leaves it).
  const scope = useThemeScopeClass()
  return (
    <DialogPrimitive.Portal>
      <DialogPrimitive.Overlay
        data-slot="dialog-overlay"
        className={cn(
          scope,
          'fixed inset-0 z-50 bg-scrim backdrop-blur-[2px]',
          'data-[state=open]:animate-in data-[state=open]:fade-in-0 data-[state=closed]:animate-out data-[state=closed]:fade-out-0',
        )}
      />
      <DialogPrimitive.Content
        data-slot="dialog-content"
        className={cn(
          scope,
          'fixed z-50 flex flex-col gap-4 overflow-y-auto overscroll-contain border *:shrink-0 border-border-strong bg-surface-raised p-6 text-popover-foreground shadow-e2',
          // Phones: a bottom sheet, full width, safe-area aware.
          'inset-x-0 bottom-0 max-h-[90dvh] rounded-t-xl pb-[max(1.5rem,env(safe-area-inset-bottom))]',
          'data-[state=open]:animate-in data-[state=open]:fade-in-0 data-[state=open]:slide-in-from-bottom-8 data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=closed]:slide-out-to-bottom-8',
          // sm and up: a centred dialog.
          'sm:inset-x-auto sm:top-1/2 sm:bottom-auto sm:left-1/2 sm:max-h-[calc(100dvh-4rem)] sm:w-[calc(100%-2rem)] sm:-translate-x-1/2 sm:-translate-y-1/2 sm:rounded-lg sm:pb-6',
          'sm:data-[state=open]:slide-in-from-bottom-0 sm:data-[state=open]:zoom-in-95 sm:data-[state=closed]:slide-out-to-bottom-0 sm:data-[state=closed]:zoom-out-95',
          size === 'sm' ? 'sm:max-w-sm' : size === 'lg' ? 'sm:max-w-2xl' : 'sm:max-w-lg',
          className,
        )}
        {...props}
      >
        {children}
        <DialogPrimitive.Close
          className={cn(
            'absolute top-3 right-3 inline-flex size-9 cursor-pointer items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-hover hover:text-foreground',
            focusRing,
          )}
        >
          <XIcon className="size-4" aria-hidden="true" />
          <span className="sr-only">{closeLabel}</span>
        </DialogPrimitive.Close>
      </DialogPrimitive.Content>
    </DialogPrimitive.Portal>
  )
}

export function DialogHeader({ className, ...props }: ComponentProps<'div'>) {
  return (
    <div
      data-slot="dialog-header"
      className={cn('grid gap-2 pr-8 text-left', className)}
      {...props}
    />
  )
}

/** Scrolling content between the header and the footer (optional; any child works). */
export function DialogBody({ className, ...props }: ComponentProps<'div'>) {
  return <div data-slot="dialog-body" className={cn('grid gap-4', className)} {...props} />
}

/**
 * The dialog's buttons: Cancel first, then the action. Stacked in that same order on phones, so
 * what you see matches the order Tab takes (WCAG 2.4.3, 1.3.2). It sticks to the bottom of a
 * dialog whose content scrolls.
 */
export function DialogFooter({ className, ...props }: ComponentProps<'div'>) {
  return (
    <div
      data-slot="dialog-footer"
      className={cn(
        // Sticky offsets count from the content box, so `bottom` cancels the dialog's bottom
        // padding and the negative margins pull the footer over it, flush with the edge.
        'sticky -bottom-6 z-10 -mx-6 -mb-6 mt-auto flex flex-col gap-2 border-t bg-surface-raised px-6 py-4 sm:flex-row sm:flex-wrap sm:justify-end',
        'max-sm:-bottom-[max(1.5rem,env(safe-area-inset-bottom))] max-sm:-mb-[max(1.5rem,env(safe-area-inset-bottom))] max-sm:pb-[max(1rem,env(safe-area-inset-bottom))]',
        className,
      )}
      {...props}
    />
  )
}

export function DialogTitle({ className, ...props }: ComponentProps<typeof DialogPrimitive.Title>) {
  return (
    <DialogPrimitive.Title
      data-slot="dialog-title"
      className={cn('font-display text-lg leading-6 font-medium', className)}
      {...props}
    />
  )
}

export function DialogDescription({
  className,
  ...props
}: ComponentProps<typeof DialogPrimitive.Description>) {
  return (
    <DialogPrimitive.Description
      data-slot="dialog-description"
      className={cn('text-sm text-muted-foreground', className)}
      {...props}
    />
  )
}
