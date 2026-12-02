import type { ComponentProps, ReactNode } from 'react'

import { cn } from '../cn'

export interface PageHeaderProps extends Omit<ComponentProps<'header'>, 'title'> {
  /** The page's h1 (the RouteAnnouncer reads it as the page name). */
  title: ReactNode
  /** One line under the title: what this page is for, or its key facts. */
  description?: ReactNode
  /** A `<Breadcrumbs>` above the title. */
  breadcrumbs?: ReactNode
  /** Buttons on the right: secondary first, the primary action last (Tab order). */
  actions?: ReactNode
  /** Something next to the title, such as a status `Badge`. */
  meta?: ReactNode
  /** A bottom border separating the header from the content (default true). */
  divider?: boolean
  /** The title's element: `h1` on a page; another level for a header inside a page section. */
  titleAs?: 'h1' | 'h2' | 'h3' | 'h4'
}

/**
 * The top of a page: breadcrumbs, the title (h1, `type-h1`: 30px, 24px on phones), a short
 * description and the page actions. On phones the actions wrap under the title.
 */
export function PageHeader({
  title,
  description,
  breadcrumbs,
  actions,
  meta,
  divider = true,
  titleAs: Title = 'h1',
  className,
  ...props
}: PageHeaderProps) {
  return (
    <header
      data-slot="page-header"
      className={cn('grid gap-3 pb-6', divider && 'mb-card border-b', className)}
      {...props}
    >
      {breadcrumbs}
      <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
        <div className="grid min-w-0 gap-1.5">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <Title className="type-h1 min-w-0 text-foreground">{title}</Title>
            {meta}
          </div>
          {description && (
            <div className="max-w-prose text-[0.9375rem] leading-6 text-muted-foreground">
              {description}
            </div>
          )}
        </div>
        {actions && (
          <div
            data-slot="page-header-actions"
            className="flex max-w-full min-w-0 shrink-0 flex-wrap items-center gap-2"
          >
            {actions}
          </div>
        )}
      </div>
    </header>
  )
}
