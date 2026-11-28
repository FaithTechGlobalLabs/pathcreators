import { createContext } from 'react'

import type { Theme } from './theme'

export interface ThemeContextValue {
  theme: Theme
  setTheme: (theme: Theme) => void
  toggleTheme: () => void
}

export const ThemeContext = createContext<ThemeContextValue | null>(null)

/** The theme of the nearest ThemeScope, so portalled content (dialogs) can keep it. */
export const ThemeScopeContext = createContext<Theme | null>(null)
