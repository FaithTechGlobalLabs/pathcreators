import {
  CircleAlertIcon,
  CircleCheckIcon,
  InfoIcon,
  TriangleAlertIcon,
  type LucideIcon,
} from 'lucide-react'
import type { ComponentProps, ReactNode } from 'react'

import { cn } from '../cn'
import { alertVariants, type AlertVariantProps } from './alert-variants'

const defaultIcons: Record<NonNullable<AlertVariantProps['variant']>, LucideIcon> = {
  default: InfoIcon,
  info: InfoIcon,
  success: CircleCheckIcon,
  warning: TriangleAlertIcon,
  destructive: CircleAlertIcon,
  danger: CircleAlertIcon,
}

export type AlertProps = ComponentProps<'div'> &
  AlertVariantProps & {
    /**
     * `true` shows the variant's own icon (info, check, warning triangle, alert circle); a node
     * shows that icon. Leave it out when you pass an icon as the first child yourself.
     */
    icon?: ReactNode
    /** A title, shown in semibold above the children (same as an `AlertTitle` child). */
    title?: ReactNode
    /** Buttons or links on the right (stacked under the text on phones). */
    action?: ReactNode
  }

/**
 * A message box. It is a polite `status` by default; use `role="alert"` only for problems that
 * appear while the person is working and need attention now.
 */
export function Alert({
  className,
  variant,
  role = 'status',
  icon,
  title,
  action,
  children,
  ...props
}: AlertProps) {
  const Icon = defaultIcons[variant ?? 'default']
  const iconNode = icon === true ? <Icon aria-hidden="true" /> : icon || null
  return (
    <div
      data-slot="alert"
      data-variant={variant ?? 'default'}
      role={role}
      className={cn(alertVariants({ variant }), action && 'sm:pr-3', className)}
      {...props}
    >
      {iconNode}
      {title && <AlertTitle>{title}</AlertTitle>}
      {action ? (
        <div className="col-start-2 flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
          <div className="grid gap-0.5 [&>*]:col-start-1!">{children}</div>
          <div className="flex shrink-0 flex-wrap gap-2 sm:-my-1">{action}</div>
        </div>
      ) : (
        children
      )}
    </div>
  )
}

export function AlertTitle({ className, ...props }: ComponentProps<'p'>) {
  return (
    <p
      data-slot="alert-title"
      className={cn('col-start-2 leading-5 font-semibold text-foreground', className)}
      {...props}
    />
  )
}

export function AlertDescription({ className, ...props }: ComponentProps<'div'>) {
  return (
    <div
      data-slot="alert-description"
      className={cn(
        'col-start-2 grid gap-1 leading-5 text-muted-foreground [&_a]:text-foreground [&_a]:underline [&_a]:underline-offset-4',
        className,
      )}
      {...props}
    />
  )
}
