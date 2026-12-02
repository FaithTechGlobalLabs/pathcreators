import { cn } from '../cn'

/**
 * The focus indicator from the brand guide (§10 "Focus"): a 2px ring in `--ring` with a 2px
 * offset in `--background`. Every interactive component uses it (WCAG 2.4.7, finding A7).
 */
export const focusRing =
  'focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background'

/**
 * Brand guide §10 "Input", shared by Input, Textarea and Select. 44px tall on phones (touch
 * target) and 40px from `md` up; 16px text on phones stops iOS zooming in on focus. Errors
 * (`aria-invalid`) get the destructive border; disabled fields are a quiet fill, not 50% opacity.
 */
export const inputClasses = cn(
  'flex w-full min-w-0 rounded-md border border-input bg-background px-3 py-2 text-base text-foreground md:text-sm',
  'transition-[border-color] placeholder:text-muted-foreground',
  'disabled:cursor-not-allowed disabled:border-border disabled:bg-subtle disabled:text-muted-foreground',
  'read-only:bg-subtle',
  'aria-invalid:border-destructive',
  focusRing,
)

/** Control heights: 44px on phones (touch), 40px from `md` up (brand guide §6). */
export const controlHeight = 'h-11 md:h-10'

/** The neutral hover used by every quiet control (menu items, ghost buttons, rows). Never yellow. */
export const quietHover = 'hover:bg-hover hover:text-foreground'

/** e1: menus, popovers and toasts (brand guide §7). */
export const raisedSurface =
  'border border-border-strong bg-surface-raised text-popover-foreground shadow-e1'

/** The classes of `Select`, for a select that can't use the component (add a chevron icon). */
export const selectClasses = cn(inputClasses, controlHeight, 'appearance-none pr-9')
