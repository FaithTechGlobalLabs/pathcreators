import { CircleAlertIcon, CircleCheckIcon, InfoIcon, TriangleAlertIcon } from 'lucide-react'
import { Toaster as Sonner } from 'sonner'

import { useTheme } from '../../theme/useTheme'

/**
 * The app's one toast region (Sonner), mounted once in the shell. Toasts are for non-blocking
 * confirmations ("Saved", "Link copied"); errors stay inline next to what failed. Sonner's region
 * is `aria-live="polite"`, so a toast is read without moving focus. Raised surface (e1), themed.
 *
 *   import { toast } from '../components/ui/toast'
 *   toast.success('Team name saved')
 */
export function Toaster() {
  const { theme } = useTheme()
  return (
    <Sonner
      theme={theme}
      position="bottom-right"
      containerAriaLabel="Notifications"
      icons={{
        success: <CircleCheckIcon className="size-4 text-success-subtle-foreground" />,
        info: <InfoIcon className="size-4 text-info-subtle-foreground" />,
        warning: <TriangleAlertIcon className="size-4 text-warning-subtle-foreground" />,
        error: <CircleAlertIcon className="size-4 text-destructive-subtle-foreground" />,
      }}
      toastOptions={{
        unstyled: true,
        classNames: {
          toast:
            'group flex w-(--width) items-start gap-3 rounded-lg border border-border-strong bg-surface-raised p-4 text-sm text-popover-foreground shadow-e1',
          title: 'font-medium text-foreground',
          description: 'text-muted-foreground',
          icon: 'mt-0.5 shrink-0',
          content: 'grid flex-1 gap-0.5',
          actionButton:
            'ml-auto shrink-0 cursor-pointer rounded-md bg-accent px-2.5 py-1 text-xs font-medium text-accent-foreground hover:bg-accent/90',
          cancelButton:
            'shrink-0 cursor-pointer rounded-md px-2.5 py-1 text-xs font-medium text-muted-foreground hover:bg-hover hover:text-foreground',
          closeButton:
            'border border-border-strong bg-surface-raised text-muted-foreground hover:bg-hover',
        },
      }}
    />
  )
}
