import { useCallback } from 'react'
import { useSearchParams } from 'react-router'

/**
 * Keep the open tab in the address (`?tab=people`), so a link, a reload and Back all land on it.
 * Unknown values fall back to the default; the default itself is left out of the address.
 * Changing tab replaces the history entry instead of adding one.
 */
export function useTabParam<T extends string>(
  defaultValue: T,
  values: readonly T[],
  param = 'tab',
): [T, (value: string) => void] {
  const [params, setParams] = useSearchParams()
  const raw = params.get(param)
  const value = values.find((v) => v === raw) ?? defaultValue
  const setValue = useCallback(
    (next: string) => {
      setParams(
        (current) => {
          const updated = new URLSearchParams(current)
          if (next === defaultValue) updated.delete(param)
          else updated.set(param, next)
          return updated
        },
        { replace: true, preventScrollReset: true },
      )
    },
    [setParams, defaultValue, param],
  )
  return [value, setValue]
}
