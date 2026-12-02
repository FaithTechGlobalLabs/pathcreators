import { LifeBuoyIcon } from 'lucide-react'
import { useState } from 'react'

import { Badge } from '../../components/ui/badge'
import { Button } from '../../components/ui/button'
import {
  Sheet,
  SheetBody,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from '../../components/ui/sheet'
import { useMediaQuery } from '../../components/ui/use-media-query'
import { HelpPanel } from './HelpPanel'
import { openRequests, useTeamHelpRequests } from './team'

/**
 * The team page's "Get help" button and its drawer (audit T-06): one press from anywhere on the
 * page, with the count of requests still open. A side drawer on wider screens, a bottom sheet
 * on phones. Focus goes into the drawer and back to the button when it closes.
 */
export function HelpSheet({ teamId, timeZone }: { teamId: string; timeZone: string }) {
  const [open, setOpen] = useState(false)
  const wide = useMediaQuery('(min-width: 40rem)')
  const requests = useTeamHelpRequests(teamId, true)
  const waiting = openRequests(requests.data?.requests).length
  return (
    <Sheet open={open} onOpenChange={setOpen}>
      <SheetTrigger asChild>
        <Button variant="outline" className="max-sm:h-11">
          <LifeBuoyIcon aria-hidden="true" />
          Get help{' '}
          {waiting > 0 && (
            <Badge variant="warning" className="ml-0.5">
              {waiting} open
            </Badge>
          )}
        </Button>
      </SheetTrigger>
      <SheetContent side={wide ? 'right' : 'bottom'} size="lg" closeLabel="Close Get help">
        <SheetHeader>
          <SheetTitle>Get help</SheetTitle>
          <SheetDescription>
            Ask your event's organizers, and follow your requests.
          </SheetDescription>
        </SheetHeader>
        <SheetBody>
          <HelpPanel teamId={teamId} timeZone={timeZone} />
        </SheetBody>
      </SheetContent>
    </Sheet>
  )
}
