import { EllipsisIcon } from 'lucide-react'
import { forwardRef, type ReactNode } from 'react'

import { Button } from '../../../components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '../../../components/ui/dropdown-menu'

export interface RowMenuItem {
  label: string
  onSelect: () => void
  icon?: ReactNode
  /** Red, after a separator: removing, pausing, closing (C-09). */
  destructive?: boolean
  disabled?: boolean
}

/**
 * The "⋯" menu for a row or a panel: secondary and destructive actions live here, out of the
 * way, instead of a row of buttons (C-09). Destructive items come last, after a separator.
 * The trigger forwards its ref so a dialog opened from an item can give focus back to it.
 */
export const RowMenu = forwardRef<
  HTMLButtonElement,
  {
    /** The trigger's name: "More actions for Lamplight". */
    label: string
    items: RowMenuItem[]
    disabled?: boolean
    variant?: 'ghost' | 'outline'
    /** Show this text next to the dots ("More"); icon only by default. */
    text?: string
  }
>(function RowMenu({ label, items, disabled = false, variant = 'ghost', text }, ref) {
  const safe = items.filter((i) => !i.destructive)
  const danger = items.filter((i) => i.destructive)
  if (items.length === 0) return null
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          ref={ref}
          variant={variant}
          size={text ? 'sm' : 'icon-sm'}
          aria-label={text ? undefined : label}
          disabled={disabled}
        >
          <EllipsisIcon aria-hidden="true" />
          {text}
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="min-w-52">
        {safe.map((item) => (
          <DropdownMenuItem key={item.label} disabled={item.disabled} onSelect={item.onSelect}>
            {item.icon}
            {item.label}
          </DropdownMenuItem>
        ))}
        {safe.length > 0 && danger.length > 0 && <DropdownMenuSeparator />}
        {danger.map((item) => (
          <DropdownMenuItem
            key={item.label}
            variant="destructive"
            disabled={item.disabled}
            onSelect={item.onSelect}
          >
            {item.icon}
            {item.label}
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  )
})
