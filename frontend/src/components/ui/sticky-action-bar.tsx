import type { ComponentProps, ReactNode } from 'react'

import { cn } from '../cn'
import { Button } from './button'

/**
 * A bar pinned to the bottom of the viewport for a wizard's or a form's actions. Put the buttons
 * in Tab order, Back first, then the primary (audit F-05): it shows them in that order, Back on
 * the left and the primary on the right. Safe-area aware on phones. Leave room for it at the end
 * of the page (`pb-24`) so it never covers the last field.
 */
export function StickyActionBar({
  children,
  message,
  width = 'page',
  className,
  ...props
}: ComponentProps<'div'> & {
  /** A short status on the left ("2 answers missing", "Unsaved changes"). */
  message?: ReactNode
  /** Line the buttons up with the content column: `narrow`, `content` or `page` (default). */
  width?: 'narrow' | 'content' | 'page'
}) {
  return (
    <div
      data-slot="sticky-action-bar"
      className={cn(
        'sticky bottom-0 z-30 -mx-4 mt-section border-t bg-background/90 px-4 py-3 backdrop-blur-sm sm:-mx-(--page-padding) sm:px-(--page-padding)',
        'pb-[max(0.75rem,env(safe-area-inset-bottom))]',
        className,
      )}
      {...props}
    >
      <div
        className={cn(
          'mx-auto flex w-full items-center gap-3',
          width === 'narrow'
            ? 'max-w-narrow'
            : width === 'content'
              ? 'max-w-content'
              : 'max-w-page',
        )}
      >
        {message && (
          <div className="min-w-0 flex-1 truncate text-sm text-muted-foreground max-sm:hidden">
            {message}
          </div>
        )}
        <div
          className={cn(
            'flex flex-1 items-center gap-2 [&>*:last-child]:ml-auto sm:flex-none',
            message ? 'sm:ml-auto' : 'sm:flex-1',
            'max-sm:[&>*]:flex-1',
          )}
        >
          {children}
        </div>
      </div>
    </div>
  )
}

/**
 * "Unsaved changes" with Discard and Save, shown only while the form is dirty. Save is a submit
 * button for the surrounding form unless `onSave` is given. Uses `busy` while saving, so focus
 * stays put if the save fails (audit F-06).
 */
export function StickySaveBar({
  dirty,
  saving = false,
  onDiscard,
  onSave,
  message = 'You have unsaved changes',
  saveLabel = 'Save changes',
  savingLabel = 'Saving…',
  discardLabel = 'Discard',
  width,
  className,
}: {
  dirty: boolean
  saving?: boolean
  onDiscard: () => void
  onSave?: () => void
  message?: ReactNode
  saveLabel?: string
  savingLabel?: string
  discardLabel?: string
  width?: 'narrow' | 'content' | 'page'
  className?: string
}) {
  if (!dirty && !saving) return null
  return (
    <StickyActionBar
      message={message}
      width={width}
      className={className}
      role="region"
      aria-label="Unsaved changes"
    >
      <Button variant="ghost" onClick={onDiscard} disabled={saving}>
        {discardLabel}
      </Button>
      <Button type={onSave ? 'button' : 'submit'} busy={saving} onClick={onSave}>
        {saving ? savingLabel : saveLabel}
      </Button>
    </StickyActionBar>
  )
}
