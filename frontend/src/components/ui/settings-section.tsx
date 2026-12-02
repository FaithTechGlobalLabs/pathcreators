import { useId, type ComponentProps, type ReactNode } from 'react'

import { cn } from '../cn'

/**
 * One group of settings: the title and a description on the left, the fields on the right
 * (stacked on phones). A labelled `section`, so it shows up in the landmarks list. Put a
 * `DangerZone`-style destructive group last with `tone="danger"`.
 */
export function SettingsSection({
  title,
  description,
  children,
  footer,
  tone = 'default',
  headingLevel = 2,
  landmark = true,
  className,
  ...props
}: Omit<ComponentProps<'section'>, 'title'> & {
  title: ReactNode
  description?: ReactNode
  /** Actions under the fields (a Save button for this section). */
  footer?: ReactNode
  tone?: 'default' | 'danger'
  headingLevel?: 2 | 3 | 4
  /** A named region (default). Turn off where the same title repeats (the gallery). */
  landmark?: boolean
}) {
  const id = useId()
  const Heading = `h${String(headingLevel)}` as 'h2' | 'h3' | 'h4'
  return (
    <section
      data-slot="settings-section"
      aria-labelledby={landmark ? `${id}-title` : undefined}
      className={cn(
        'grid gap-x-10 gap-y-4 border-b py-section first:pt-0 last:border-b-0 md:grid-cols-[minmax(0,18rem)_minmax(0,1fr)]',
        className,
      )}
      {...props}
    >
      <div className="grid content-start gap-1">
        <Heading
          id={`${id}-title`}
          className={cn('type-h3', tone === 'danger' ? 'text-destructive' : 'text-foreground')}
        >
          {title}
        </Heading>
        {description && <div className="text-sm text-muted-foreground">{description}</div>}
      </div>
      <div
        className={cn(
          'grid min-w-0 gap-field rounded-lg border bg-card p-card',
          tone === 'danger' && 'border-destructive-border',
        )}
      >
        {children}
        {footer && (
          <div className="-mx-6 -mb-6 mt-2 flex flex-wrap items-center justify-end gap-2 border-t bg-subtle px-6 py-3">
            {footer}
          </div>
        )}
      </div>
    </section>
  )
}
