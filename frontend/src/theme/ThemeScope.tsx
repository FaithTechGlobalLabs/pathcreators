import type { HTMLAttributes } from 'react'

import { cn } from '../components/cn'
import { ThemeScopeContext } from './context'
import type { Theme } from './theme'

/**
 * Renders its children in a fixed theme, whatever the page theme is. The component gallery uses
 * it to show every component in dark and light side by side. Dialogs opened inside keep the
 * scope's theme (see useThemeScopeClass).
 */
export function ThemeScope({
  theme,
  className,
  ...props
}: { theme: Theme } & HTMLAttributes<HTMLDivElement>) {
  return (
    <ThemeScopeContext value={theme}>
      <div
        data-theme-scope={theme}
        className={cn(theme, 'bg-background text-foreground', className)}
        {...props}
      />
    </ThemeScopeContext>
  )
}
