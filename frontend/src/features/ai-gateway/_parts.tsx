import { PlusIcon } from 'lucide-react'
import { useState, type ComponentProps, type ReactNode } from 'react'

import { cn } from '../../components/cn'
import { Button } from '../../components/ui/button'
import { Input } from '../../components/ui/input'
import {
  Sheet,
  SheetBody,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from '../../components/ui/sheet'
import { Skeleton } from '../../components/ui/skeleton'

/**
 * "Add …" in a side sheet (C-11): the form is out of the way until you want it. The sheet stays
 * open after saving, with the confirmation, so you can add another.
 */
export function AddSheet({
  label,
  title,
  description,
  children,
}: {
  /** The button: "Add upstream". */
  label: string
  title: string
  description: ReactNode
  children: ReactNode
}) {
  const [open, setOpen] = useState(false)
  return (
    <Sheet open={open} onOpenChange={setOpen}>
      <Button
        onClick={() => {
          setOpen(true)
        }}
      >
        <PlusIcon aria-hidden="true" />
        {label}
      </Button>
      <SheetContent size="lg">
        <SheetHeader>
          <SheetTitle>{title}</SheetTitle>
          <SheetDescription>{description}</SheetDescription>
        </SheetHeader>
        <SheetBody>{children}</SheetBody>
      </SheetContent>
    </Sheet>
  )
}

/** The row above a tab's table: what it is, then its "Add" button. */
export function TabToolbar({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
      <div className="max-w-prose text-sm text-muted-foreground">{children}</div>
      {action && <div className="shrink-0">{action}</div>}
    </div>
  )
}

/** Shapes of a table while it loads, and "Loading …" once for screen readers. */
export function TableSkeleton({ label, rows = 3 }: { label: string; rows?: number }) {
  return (
    <div aria-busy="true" className="grid gap-2 rounded-lg border p-3">
      <p role="status" className="sr-only">
        {label}…
      </p>
      <Skeleton className="h-8 w-full" />
      {Array.from({ length: rows }, (_, i) => (
        <Skeleton key={i} className="h-11 w-full" />
      ))}
    </div>
  )
}

/**
 * A number with its unit around it: "$ [ 3.00 ] per million tokens" (C-10, C-11). The units are
 * shown, and read with the field (they are part of its description).
 */
export function UnitInput({
  prefix,
  suffix,
  className,
  ...props
}: ComponentProps<typeof Input> & { prefix?: string; suffix?: string }) {
  return (
    <div className={cn('relative flex items-center', className)}>
      {prefix && (
        <span
          aria-hidden="true"
          className="pointer-events-none absolute left-3 text-sm text-muted-foreground"
        >
          {prefix}
        </span>
      )}
      <Input {...props} className={cn('tabular-nums', prefix && 'pl-7', suffix && 'pr-36')} />
      {suffix && (
        <span
          aria-hidden="true"
          className="pointer-events-none absolute right-3 text-sm whitespace-nowrap text-muted-foreground"
        >
          {suffix}
        </span>
      )}
    </div>
  )
}
