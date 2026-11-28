import { MoonIcon, SunIcon } from 'lucide-react'

import { Button } from '../components/ui/button'
import { useTheme } from '../theme/useTheme'

/** Switches between the dark (default) and light theme; the choice is remembered. */
export function ThemeToggle() {
  const { theme, toggleTheme } = useTheme()
  const next = theme === 'dark' ? 'light' : 'dark'
  return (
    <Button
      variant="ghost"
      size="icon"
      onClick={toggleTheme}
      aria-label={`Switch to ${next} theme`}
      title={`Switch to ${next} theme`}
    >
      {theme === 'dark' ? <SunIcon aria-hidden="true" /> : <MoonIcon aria-hidden="true" />}
    </Button>
  )
}
