import { useContext } from 'react'

import { ThemeContext, ThemeScopeContext, type ThemeContextValue } from './context'

export function useTheme(): ThemeContextValue {
  const value = useContext(ThemeContext)
  if (!value) throw new Error('useTheme must be used inside <ThemeProvider>')
  return value
}

/**
 * The class to put on content that is portalled out of its ThemeScope (dialogs), or undefined
 * outside any scope, where the content simply follows <html>.
 */
export function useThemeScopeClass(): string | undefined {
  return useContext(ThemeScopeContext) ?? undefined
}
