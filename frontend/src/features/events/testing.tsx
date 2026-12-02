import { ThemeProvider } from '../../theme/ThemeProvider'
import { Toaster } from '../../components/ui/toaster'

/** The shell's toast region, for unit tests of pages that confirm with a toast. */
export function TestToaster() {
  return (
    <ThemeProvider defaultTheme="dark">
      <Toaster />
    </ThemeProvider>
  )
}
