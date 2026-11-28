/**
 * Dark/light theme state. Dark is the default, as in Pathfinder (brand guide §4.5): with no
 * class on <html> the CSS already renders dark, so a page without JavaScript is dark too.
 *
 * The choice is saved in localStorage under THEME_STORAGE_KEY. index.html reads the same key
 * in a tiny inline script before first paint, so a light-theme user never sees a dark flash.
 */
export const THEMES = ['dark', 'light'] as const
export type Theme = (typeof THEMES)[number]

export const DEFAULT_THEME: Theme = 'dark'
export const THEME_STORAGE_KEY = 'pathcreators-theme'

export function isTheme(value: unknown): value is Theme {
  return value === 'dark' || value === 'light'
}

/** The saved theme, or the default when nothing (or something unusable) is saved. */
export function readStoredTheme(storage: Pick<Storage, 'getItem'> | undefined = safeStorage()) {
  try {
    const value = storage?.getItem(THEME_STORAGE_KEY)
    return isTheme(value) ? value : DEFAULT_THEME
  } catch {
    return DEFAULT_THEME
  }
}

export function storeTheme(
  theme: Theme,
  storage: Pick<Storage, 'setItem'> | undefined = safeStorage(),
) {
  try {
    storage?.setItem(THEME_STORAGE_KEY, theme)
  } catch {
    // Private mode or blocked storage: the theme still applies for this visit.
  }
}

/** Put exactly one theme class on the element (normally <html>). */
export function applyTheme(theme: Theme, element: HTMLElement = document.documentElement) {
  element.classList.remove(...THEMES)
  element.classList.add(theme)
}

function safeStorage(): Storage | undefined {
  try {
    return typeof window === 'undefined' ? undefined : window.localStorage
  } catch {
    return undefined
  }
}
