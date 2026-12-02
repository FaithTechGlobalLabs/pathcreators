import { Tooltip as TooltipPrimitive } from 'radix-ui'
import type { ComponentProps, ReactNode } from 'react'

import { useThemeScopeClass } from '../../theme/useTheme'
import { cn } from '../cn'

/**
 * A short label on hover and keyboard focus (Radix): for icon-only controls that already have an
 * accessible name. Never put information only in a tooltip; it doesn't show on touch.
 *
 *   <Tooltip content="Collapse sidebar"><Button size="icon" aria-label="Collapse sidebar">…</Button></Tooltip>
 */
export function Tooltip({
  content,
  children,
  side = 'right',
  delayDuration = 300,
  disabled = false,
  ...props
}: Omit<ComponentProps<typeof TooltipPrimitive.Content>, 'content'> & {
  content: ReactNode
  /** The trigger: one focusable element (rendered with asChild). */
  children: ReactNode
  delayDuration?: number
  /** Render the trigger without a tooltip. */
  disabled?: boolean
}) {
  const scope = useThemeScopeClass()
  if (disabled) return children
  return (
    <TooltipPrimitive.Provider delayDuration={delayDuration}>
      <TooltipPrimitive.Root>
        <TooltipPrimitive.Trigger asChild>{children}</TooltipPrimitive.Trigger>
        <TooltipPrimitive.Portal>
          <TooltipPrimitive.Content
            data-slot="tooltip"
            side={side}
            sideOffset={8}
            className={cn(
              scope,
              'z-50 rounded-md border border-border-strong bg-surface-raised px-2 py-1 text-xs font-medium text-foreground shadow-e1',
              'data-[state=delayed-open]:animate-in data-[state=delayed-open]:fade-in-0 data-[state=closed]:animate-out data-[state=closed]:fade-out-0',
            )}
            {...props}
          >
            {content}
          </TooltipPrimitive.Content>
        </TooltipPrimitive.Portal>
      </TooltipPrimitive.Root>
    </TooltipPrimitive.Provider>
  )
}
