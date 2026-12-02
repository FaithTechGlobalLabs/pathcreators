import { Tabs as TabsPrimitive } from 'radix-ui'
import { createContext, useContext, type ComponentProps } from 'react'

import { cn } from '../cn'
import { focusRing } from './styles'

type TabsVariant = 'line' | 'segmented'
const VariantContext = createContext<TabsVariant>('line')

/**
 * Tabs (Radix, WAI-ARIA tabs pattern): arrow keys move between tabs, Tab moves into the panel.
 * `line` (default) is an underlined row for page sections; `segmented` a compact pill switch.
 * To keep the tab in the address (`?tab=`), pass `useTabParam()` as value/onValueChange:
 *
 *   const [tab, setTab] = useTabParam('overview', ['overview', 'people'])
 *   <Tabs value={tab} onValueChange={setTab}>…</Tabs>
 */
export function Tabs({
  className,
  variant = 'line',
  ...props
}: ComponentProps<typeof TabsPrimitive.Root> & { variant?: TabsVariant }) {
  return (
    <VariantContext value={variant}>
      <TabsPrimitive.Root
        data-slot="tabs"
        data-variant={variant}
        className={cn('flex flex-col gap-4', className)}
        {...props}
      />
    </VariantContext>
  )
}

export function TabsList({ className, ...props }: ComponentProps<typeof TabsPrimitive.List>) {
  const variant = useContext(VariantContext)
  return (
    <TabsPrimitive.List
      data-slot="tabs-list"
      className={cn(
        variant === 'line'
          ? 'flex w-full items-center gap-1 overflow-x-auto border-b [scrollbar-width:none]'
          : 'inline-flex w-fit items-center gap-0.5 rounded-lg border bg-subtle p-0.5',
        className,
      )}
      {...props}
    />
  )
}

export function TabsTrigger({ className, ...props }: ComponentProps<typeof TabsPrimitive.Trigger>) {
  const variant = useContext(VariantContext)
  return (
    <TabsPrimitive.Trigger
      data-slot="tabs-trigger"
      className={cn(
        'inline-flex shrink-0 cursor-pointer items-center justify-center gap-1.5 text-sm font-medium whitespace-nowrap text-muted-foreground transition-colors',
        'hover:text-foreground disabled:pointer-events-none disabled:opacity-60 [&_svg]:size-4',
        variant === 'line'
          ? 'relative -mb-px h-10 rounded-t-md border-b-2 border-transparent px-3 data-[state=active]:border-primary data-[state=active]:text-foreground'
          : 'h-8 rounded-md px-3 data-[state=active]:bg-surface-raised data-[state=active]:text-foreground data-[state=active]:shadow-e1',
        focusRing,
        'focus-visible:ring-offset-0',
        className,
      )}
      {...props}
    />
  )
}

export function TabsContent({ className, ...props }: ComponentProps<typeof TabsPrimitive.Content>) {
  return (
    <TabsPrimitive.Content
      data-slot="tabs-content"
      className={cn('rounded-sm', focusRing, className)}
      {...props}
    />
  )
}
