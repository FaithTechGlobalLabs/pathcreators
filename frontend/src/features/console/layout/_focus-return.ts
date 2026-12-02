import { useCallback, useRef } from 'react'

/**
 * A dialog opened from a menu has no trigger of its own: when it closes, put focus back on the
 * menu's button (after Radix has finished moving it), so keyboard users keep their place.
 */
export function useFocusReturn() {
  const ref = useRef<HTMLButtonElement>(null)
  const restore = useCallback(() => {
    requestAnimationFrame(() => {
      if (ref.current?.isConnected) ref.current.focus()
    })
  }, [])
  return [ref, restore] as const
}
