import { ChevronRightIcon } from 'lucide-react'
import type { ReactNode } from 'react'
import { Link } from 'react-router'

import { cn } from '../cn'
import { focusRing } from './styles'

export interface BreadcrumbItem {
  label: ReactNode
  /** Where it goes. Leave it out on the last item: that's the current page. */
  to?: string
}

/**
 * Where this page sits: "Events / Beirut Build Night / Lamplight". A `nav` named "Breadcrumb";
 * the last item is the current page (`aria-current="page"`) and is not a link. On phones only the
 * parent shows, as a "‹ Back to …" style link, so the line never wraps.
 */
export function Breadcrumbs({
  items,
  className,
  label = 'Breadcrumb',
}: {
  items: BreadcrumbItem[]
  className?: string
  label?: string
}) {
  const parentIndex = items.length - 2
  return (
    <nav data-slot="breadcrumbs" aria-label={label} className={className}>
      <ol className="flex min-w-0 flex-wrap items-center gap-1 text-sm text-muted-foreground">
        {items.map((item, i) => {
          const last = i === items.length - 1
          return (
            <li
              key={i}
              className={cn(
                'inline-flex min-w-0 items-center gap-1',
                // Phones: only the parent, the step back.
                i !== parentIndex && 'max-sm:hidden',
              )}
            >
              {i > 0 && (
                <ChevronRightIcon
                  aria-hidden="true"
                  className="size-3.5 shrink-0 text-muted-foreground/70 max-sm:hidden"
                />
              )}
              {last || !item.to ? (
                <span
                  aria-current={last ? 'page' : undefined}
                  className={cn('truncate', last && 'font-medium text-foreground')}
                >
                  {item.label}
                </span>
              ) : (
                <Link
                  to={item.to}
                  className={cn(
                    'truncate rounded-sm transition-colors hover:text-foreground',
                    "max-sm:before:mr-1 max-sm:before:content-['‹']",
                    focusRing,
                  )}
                >
                  {item.label}
                </Link>
              )}
            </li>
          )
        })}
      </ol>
    </nav>
  )
}
