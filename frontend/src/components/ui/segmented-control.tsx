import { ToggleGroup } from 'radix-ui'
import type { ReactNode } from 'react'

import { cn } from '../cn'
import { focusRing } from './styles'

export interface SegmentedOption<T extends string> {
  value: T
  label: ReactNode
  /** A count after the label ("Live 3"). */
  count?: number
}

/**
 * Pick one of a few views or filters ("Live / Upcoming / Past"). A named radio group (role=radiogroup) of toggle buttons
 * (Radix ToggleGroup, single): arrow keys move, Space/Enter picks, and one option is always on.
 * For switching whole page sections, use `Tabs`.
 */
export function SegmentedControl<T extends string>({
  label,
  options,
  value,
  onValueChange,
  size = 'default',
  className,
}: {
  /** The group's accessible name ("Show events"). */
  label: string
  options: SegmentedOption<T>[]
  value: T
  onValueChange: (value: T) => void
  size?: 'sm' | 'default'
  className?: string
}) {
  return (
    <ToggleGroup.Root
      type="single"
      aria-label={label}
      value={value}
      onValueChange={(next) => {
        // Single choice that can't be switched off: ignore the "nothing" Radix sends on re-press.
        const option = options.find((o) => o.value === next)
        if (option) onValueChange(option.value)
      }}
      data-slot="segmented-control"
      className={cn(
        'inline-flex w-fit max-w-full items-center gap-0.5 overflow-x-auto rounded-lg border bg-subtle p-0.5',
        className,
      )}
    >
      {options.map((option) => (
        <ToggleGroup.Item
          key={option.value}
          value={option.value}
          className={cn(
            'inline-flex shrink-0 cursor-pointer items-center gap-1.5 rounded-md px-3 text-sm font-medium whitespace-nowrap text-muted-foreground transition-colors hover:text-foreground',
            size === 'sm' ? 'h-7' : 'h-8 max-sm:h-10',
            'data-[state=on]:bg-surface-raised data-[state=on]:text-foreground data-[state=on]:shadow-e1',
            focusRing,
            'focus-visible:ring-offset-0',
          )}
        >
          {option.label}
          {option.count !== undefined && ' '}
          {option.count !== undefined && (
            <span className="rounded-full bg-muted px-1.5 text-xs leading-5 tabular-nums text-muted-foreground">
              {option.count}
            </span>
          )}
        </ToggleGroup.Item>
      ))}
    </ToggleGroup.Root>
  )
}
