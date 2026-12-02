import { XIcon } from 'lucide-react'
import type { ReactNode } from 'react'

import { cn } from '../cn'
import { focusRing } from './styles'

export interface FilterChip {
  id: string
  /** What the filter is ("Status"). */
  label: string
  /** Its value ("Ready"). */
  value: ReactNode
  /** Plain-text value for the remove button's name, when `value` isn't a string. */
  valueText?: string
}

/**
 * The filters in force, as removable chips, plus "Clear all". Each ✕ is a button named
 * "Remove filter Status: Ready". Put it in a `DataTable` toolbar.
 */
export function FilterChips({
  filters,
  onRemove,
  onClearAll,
  className,
}: {
  filters: FilterChip[]
  onRemove: (id: string) => void
  onClearAll?: () => void
  className?: string
}) {
  if (filters.length === 0) return null
  return (
    <ul
      data-slot="filter-chips"
      aria-label="Filters"
      className={cn('flex flex-wrap items-center gap-1.5', className)}
    >
      {filters.map((filter) => {
        const text = filter.valueText ?? (typeof filter.value === 'string' ? filter.value : '')
        return (
          <li
            key={filter.id}
            className="inline-flex h-7 max-w-full items-center gap-1 rounded-full whitespace-nowrap border border-border-strong bg-subtle pr-0.5 pl-2.5 text-xs"
          >
            <span className="text-muted-foreground">{filter.label}:</span>
            <span className="truncate font-medium text-foreground">{filter.value}</span>
            <button
              type="button"
              aria-label={`Remove filter ${filter.label}: ${text}`}
              onClick={() => {
                onRemove(filter.id)
              }}
              className={cn(
                'inline-flex size-6 cursor-pointer items-center justify-center rounded-full text-muted-foreground transition-colors hover:bg-hover hover:text-foreground',
                focusRing,
              )}
            >
              <XIcon aria-hidden="true" className="size-3.5" />
            </button>
          </li>
        )
      })}
      {onClearAll && filters.length > 1 && (
        <li>
          <button
            type="button"
            onClick={onClearAll}
            className={cn(
              'h-7 cursor-pointer rounded-md px-2 text-xs font-medium text-muted-foreground transition-colors hover:bg-hover hover:text-foreground',
              focusRing,
            )}
          >
            Clear all
          </button>
        </li>
      )}
    </ul>
  )
}
