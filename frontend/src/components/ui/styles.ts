import { cn } from '../cn'

/**
 * The focus indicator from the brand guide (§10 "Focus"): a 2px ring in `--ring` with a 2px
 * offset in `--background`. Every interactive component uses it (WCAG 2.4.7, finding A7).
 */
export const focusRing =
  'focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background'

/** Brand guide §10 "Input". 16px text on phones stops iOS zooming in on focus. */
export const inputClasses = cn(
  'flex w-full rounded-md border border-input bg-background px-3 py-2 text-base text-foreground md:text-sm',
  'placeholder:text-muted-foreground disabled:cursor-not-allowed disabled:opacity-50',
  'aria-invalid:border-destructive',
  focusRing,
)
