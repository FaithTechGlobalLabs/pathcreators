import { XIcon } from 'lucide-react'
import { Dialog as SheetPrimitive } from 'radix-ui'
import type { ComponentProps } from 'react'

import { useThemeScopeClass } from '../../theme/useTheme'
import { cn } from '../cn'
import { focusRing } from './styles'

/**
 * A side drawer (Radix Dialog): the phone navigation, a detail panel next to a table, a help
 * request. Modal: a dark scrim, focus trapped inside, Escape closes and focus returns to the
 * trigger. `size` sets the width of a left or right sheet: `sm` 320px (navigation), `default`
 * 400px, `lg` 560px and `xl` 640px (detail panels); it is always at most the screen minus 3rem.
 * `side="bottom"` is a bottom sheet.
 */
export const Sheet = SheetPrimitive.Root
export const SheetTrigger = SheetPrimitive.Trigger
export const SheetClose = SheetPrimitive.Close

const widths = {
  sm: 'sm:max-w-80',
  default: 'sm:max-w-100',
  lg: 'sm:max-w-140',
  xl: 'sm:max-w-160',
} as const

export type SheetSide = 'left' | 'right' | 'bottom' | 'top'

export function SheetContent({
  className,
  children,
  side = 'right',
  size = 'default',
  closeLabel = 'Close',
  hideClose = false,
  ...props
}: ComponentProps<typeof SheetPrimitive.Content> & {
  side?: SheetSide
  size?: keyof typeof widths
  closeLabel?: string
  /** Leave out the ✕ button (when the sheet has its own close control). */
  hideClose?: boolean
}) {
  const scope = useThemeScopeClass()
  return (
    <SheetPrimitive.Portal>
      <SheetPrimitive.Overlay
        data-slot="sheet-overlay"
        className={cn(
          scope,
          'fixed inset-0 z-50 bg-scrim backdrop-blur-[2px]',
          'data-[state=open]:animate-in data-[state=open]:fade-in-0 data-[state=closed]:animate-out data-[state=closed]:fade-out-0',
        )}
      />
      <SheetPrimitive.Content
        data-slot="sheet-content"
        data-side={side}
        className={cn(
          scope,
          'fixed z-50 flex flex-col border-border-strong bg-surface-raised text-popover-foreground shadow-e2',
          'duration-200 ease-(--ease-standard) data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:animate-in data-[state=open]:fade-in-0',
          side === 'right' &&
            'inset-y-0 right-0 w-[calc(100%-3rem)] border-l data-[state=closed]:slide-out-to-right data-[state=open]:slide-in-from-right',
          side === 'left' &&
            'inset-y-0 left-0 w-[calc(100%-3rem)] border-r data-[state=closed]:slide-out-to-left data-[state=open]:slide-in-from-left',
          (side === 'right' || side === 'left') && widths[size],
          side === 'bottom' &&
            'inset-x-0 bottom-0 max-h-[90dvh] rounded-t-xl border-t data-[state=closed]:slide-out-to-bottom data-[state=open]:slide-in-from-bottom',
          side === 'top' &&
            'inset-x-0 top-0 max-h-[90dvh] border-b data-[state=closed]:slide-out-to-top data-[state=open]:slide-in-from-top',
          className,
        )}
        {...props}
      >
        {children}
        {!hideClose && (
          <SheetPrimitive.Close
            className={cn(
              'absolute top-3 right-3 inline-flex size-9 cursor-pointer items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-hover hover:text-foreground',
              focusRing,
            )}
          >
            <XIcon className="size-4" aria-hidden="true" />
            <span className="sr-only">{closeLabel}</span>
          </SheetPrimitive.Close>
        )}
      </SheetPrimitive.Content>
    </SheetPrimitive.Portal>
  )
}

export function SheetHeader({ className, ...props }: ComponentProps<'div'>) {
  return (
    <div
      data-slot="sheet-header"
      className={cn('grid gap-1.5 border-b px-5 py-4 pr-14', className)}
      {...props}
    />
  )
}

/** The scrolling middle of the sheet. */
export function SheetBody({ className, ...props }: ComponentProps<'div'>) {
  return (
    <div
      data-slot="sheet-body"
      className={cn(
        'grid flex-1 grid-cols-[minmax(0,1fr)] content-start gap-4 overflow-y-auto px-5 py-4',
        className,
      )}
      {...props}
    />
  )
}

/** Actions pinned to the bottom: Cancel first, then the action (Tab order, audit F-05). */
export function SheetFooter({ className, ...props }: ComponentProps<'div'>) {
  return (
    <div
      data-slot="sheet-footer"
      className={cn(
        'mt-auto flex flex-col gap-2 border-t px-5 py-4 pb-[max(1rem,env(safe-area-inset-bottom))] sm:flex-row sm:justify-end',
        className,
      )}
      {...props}
    />
  )
}

export function SheetTitle({ className, ...props }: ComponentProps<typeof SheetPrimitive.Title>) {
  return (
    <SheetPrimitive.Title
      data-slot="sheet-title"
      className={cn('type-h3 text-foreground', className)}
      {...props}
    />
  )
}

export function SheetDescription({
  className,
  ...props
}: ComponentProps<typeof SheetPrimitive.Description>) {
  return (
    <SheetPrimitive.Description
      data-slot="sheet-description"
      className={cn('text-sm text-muted-foreground', className)}
      {...props}
    />
  )
}
