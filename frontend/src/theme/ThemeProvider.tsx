import { useCallback, useLayoutEffect, useMemo, useState, type ReactNode } from 'react'

import { ThemeContext } from './context'
import { applyTheme, readStoredTheme, storeTheme, type Theme } from './theme'

/** Holds the app-wide theme, mirrors it onto <html> and saves the user's choice. */
export function ThemeProvider({
  children,
  defaultTheme,
}: {
  children: ReactNode
  /** Overrides the saved theme (tests, previews). */
  defaultTheme?: Theme
}) {
  const [theme, setThemeState] = useState<Theme>(() => defaultTheme ?? readStoredTheme())

  useLayoutEffect(() => {
    applyTheme(theme)
  }, [theme])

  const setTheme = useCallback((next: Theme) => {
    storeTheme(next)
    setThemeState(next)
  }, [])

  const toggleTheme = useCallback(() => {
    setTheme(theme === 'dark' ? 'light' : 'dark')
  }, [setTheme, theme])

  const value = useMemo(() => ({ theme, setTheme, toggleTheme }), [theme, setTheme, toggleTheme])
  return <ThemeContext value={value}>{children}</ThemeContext>
}
