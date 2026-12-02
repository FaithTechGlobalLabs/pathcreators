import { useRef, useState } from 'react'

/**
 * A dialog opened from a row's "⋯" menu: which one is open, for which row, and focus back on the
 * menu's button when it closes (the dialog has no trigger of its own).
 */
export function useMenuDialog<K extends string>() {
  const [dialog, setDialog] = useState<{ kind: K; id: string } | null>(null)
  const returnTo = useRef<HTMLElement | null>(null)
  const show = (kind: K, id: string) => {
    // The menu is labelled by its button; remember it while the menu item still has focus.
    const menu = document.activeElement?.closest('[role="menu"]')
    const triggerId = menu?.getAttribute('aria-labelledby')
    returnTo.current = triggerId ? document.getElementById(triggerId) : null
    // Open once the menu has closed, so the two don't fight over focus.
    requestAnimationFrame(() => {
      setDialog({ kind, id })
    })
  }
  const onOpenChange = (open: boolean) => {
    if (open) return
    setDialog(null)
    const target = returnTo.current
    requestAnimationFrame(() => {
      if (target?.isConnected) target.focus()
    })
  }
  return { dialog, show, onOpenChange }
}
