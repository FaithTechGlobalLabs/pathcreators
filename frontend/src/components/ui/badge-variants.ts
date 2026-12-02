import { cva, type VariantProps } from 'class-variance-authority'

/**
 * Brand guide §10 "Badge". Status badges are `subtle` by default (tinted fill, status text and
 * border), with `appearance="solid"` for the rare badge that must shout. `warning` is never the
 * plain `text-warning` (A11): subtle uses `warning-subtle-foreground`, solid the fill.
 */
export const badgeVariants = cva(
  'inline-flex w-fit shrink-0 items-center gap-1.5 border px-2 py-0.5 text-xs leading-4 font-medium whitespace-nowrap [&_svg]:size-3',
  {
    variants: {
      variant: {
        default: '',
        secondary: '',
        outline: '',
        neutral: '',
        success: '',
        warning: '',
        info: '',
        destructive: '',
        danger: '',
      },
      appearance: { subtle: '', solid: '' },
      shape: { pill: 'rounded-full', tag: 'rounded-sm' },
    },
    compoundVariants: [
      { variant: 'default', className: 'border-transparent bg-primary text-primary-foreground' },
      {
        variant: 'secondary',
        className: 'border-transparent bg-secondary text-secondary-foreground',
      },
      { variant: 'outline', className: 'border-border-strong text-foreground' },
      { variant: 'neutral', className: 'border-border bg-subtle text-muted-foreground' },
      {
        variant: 'success',
        appearance: 'subtle',
        className: 'border-success-border bg-success-subtle text-success-subtle-foreground',
      },
      {
        variant: 'warning',
        appearance: 'subtle',
        className: 'border-warning-border bg-warning-subtle text-warning-subtle-foreground',
      },
      {
        variant: 'info',
        appearance: 'subtle',
        className: 'border-info-border bg-info-subtle text-info-subtle-foreground',
      },
      {
        variant: ['destructive', 'danger'],
        appearance: 'subtle',
        className:
          'border-destructive-border bg-destructive-subtle text-destructive-subtle-foreground',
      },
      {
        variant: 'success',
        appearance: 'solid',
        className: 'border-transparent bg-success text-success-foreground',
      },
      {
        variant: 'warning',
        appearance: 'solid',
        className: 'border-transparent bg-warning text-warning-foreground',
      },
      {
        variant: 'info',
        appearance: 'solid',
        className: 'border-transparent bg-info text-info-foreground',
      },
      {
        variant: ['destructive', 'danger'],
        appearance: 'solid',
        className: 'border-transparent bg-destructive text-destructive-foreground',
      },
    ],
    defaultVariants: { variant: 'default', appearance: 'subtle', shape: 'pill' },
  },
)

export type BadgeVariantProps = VariantProps<typeof badgeVariants>
