import { cva, type VariantProps } from 'class-variance-authority'

/**
 * Alerts are tinted, not solid slabs (X-10, audit S-10): a subtle status fill, a 1px status
 * border, the icon in the status colour and the text in `foreground`, so a routine "link expired"
 * doesn't read like a crash. `danger` is an alias of `destructive`. The subtle pairs are in
 * build_tokens.py --check.
 */
export const alertVariants = cva(
  [
    'relative grid w-full grid-cols-[0_1fr] items-start gap-y-0.5 rounded-lg border px-4 py-3 text-sm text-foreground',
    'has-[>svg]:grid-cols-[1rem_1fr] has-[>svg]:gap-x-3 [&>svg]:size-4 [&>svg]:translate-y-0.5',
  ],
  {
    variants: {
      variant: {
        default: 'bg-card [&>svg]:text-muted-foreground',
        info: 'border-info-border bg-info-subtle [&>svg]:text-info-subtle-foreground',
        success: 'border-success-border bg-success-subtle [&>svg]:text-success-subtle-foreground',
        warning: 'border-warning-border bg-warning-subtle [&>svg]:text-warning-subtle-foreground',
        destructive:
          'border-destructive-border bg-destructive-subtle [&>svg]:text-destructive-subtle-foreground',
        danger:
          'border-destructive-border bg-destructive-subtle [&>svg]:text-destructive-subtle-foreground',
      },
    },
    defaultVariants: { variant: 'default' },
  },
)

export type AlertVariantProps = VariantProps<typeof alertVariants>
