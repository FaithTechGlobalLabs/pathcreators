import { cva, type VariantProps } from 'class-variance-authority'

import { focusRing } from './styles'

/**
 * Brand guide §10 "Button". The default (alias `primary`) fill is the `accent` yellow, the one
 * colour moment: quiet variants (secondary, outline, ghost) hover to the neutral `hover` fill and
 * never turn yellow. Disabled buttons are a muted fill, not a half-transparent yellow. A `busy`
 * button keeps its colours, shows a spinner and keeps focus (audit F-06).
 */
export const buttonVariants = cva(
  [
    'relative inline-flex shrink-0 cursor-pointer items-center justify-center gap-2 whitespace-nowrap rounded-lg text-sm font-medium select-none',
    'transition-[color,background-color,border-color,opacity]',
    'disabled:pointer-events-none disabled:cursor-not-allowed',
    // Busy (aria-disabled + data-busy): full colour, a spinner and a progress cursor. Otherwise
    // aria-disabled looks like disabled (below), never a half-transparent yellow.
    'aria-disabled:pointer-events-none data-busy:cursor-progress',
    '[&_svg]:pointer-events-none [&_svg]:size-4 [&_svg]:shrink-0',
    focusRing,
  ],
  {
    variants: {
      variant: {
        default:
          'bg-accent text-accent-foreground hover:bg-accent/90 disabled:bg-muted disabled:text-muted-foreground aria-disabled:not-data-busy:bg-muted aria-disabled:not-data-busy:text-muted-foreground',
        primary:
          'bg-accent text-accent-foreground hover:bg-accent/90 disabled:bg-muted disabled:text-muted-foreground aria-disabled:not-data-busy:bg-muted aria-disabled:not-data-busy:text-muted-foreground',
        // Dark theme: black text on red, so hover lightens (darkening it fell to 4.2:1).
        destructive:
          'bg-destructive text-destructive-foreground hover:bg-destructive/90 dark:hover:bg-destructive dark:hover:brightness-110 disabled:bg-muted disabled:text-muted-foreground aria-disabled:not-data-busy:bg-muted aria-disabled:not-data-busy:text-muted-foreground',
        outline:
          'border border-border-strong bg-transparent text-foreground hover:bg-hover hover:text-foreground disabled:border-border disabled:text-muted-foreground aria-disabled:not-data-busy:text-muted-foreground',
        secondary:
          'bg-secondary text-secondary-foreground hover:bg-secondary/80 disabled:bg-muted disabled:text-muted-foreground aria-disabled:not-data-busy:bg-muted aria-disabled:not-data-busy:text-muted-foreground',
        ghost:
          'bg-transparent text-foreground hover:bg-hover hover:text-foreground disabled:text-muted-foreground aria-disabled:not-data-busy:text-muted-foreground',
        link: 'text-link underline decoration-1 underline-offset-4 hover:decoration-2 disabled:text-muted-foreground',
      },
      size: {
        default: 'h-10 px-4 py-2',
        sm: 'h-9 rounded-md px-3',
        lg: 'h-11 px-6 text-[0.9375rem]',
        icon: 'size-10',
        'icon-sm': 'size-8 rounded-md',
      },
    },
    compoundVariants: [{ variant: 'link', className: 'h-auto px-0 py-0' }],
    defaultVariants: { variant: 'default', size: 'default' },
  },
)

export type ButtonVariantProps = VariantProps<typeof buttonVariants>
