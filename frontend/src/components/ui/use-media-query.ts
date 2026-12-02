import { useSyncExternalStore } from 'react'

function canMatch(): boolean {
  // jsdom declares matchMedia but leaves it undefined.
  return typeof window !== 'undefined' && typeof window.matchMedia === 'function'
}

/**
 * Whether a media query matches, kept up to date. `fallback` is used where matchMedia doesn't
 * exist (tests, server rendering).
 */
export function useMediaQuery(query: string, fallback = true): boolean {
  return useSyncExternalStore(
    (onChange) => {
      if (!canMatch()) return () => undefined
      const list = window.matchMedia(query)
      list.addEventListener('change', onChange)
      return () => {
        list.removeEventListener('change', onChange)
      }
    },
    () => (canMatch() ? window.matchMedia(query).matches : fallback),
    () => fallback,
  )
}
