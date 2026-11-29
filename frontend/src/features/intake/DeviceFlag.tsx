import { Alert, AlertDescription, AlertTitle } from '../../components/ui/alert'
import type { DeviceOption } from './api'
import { isFlagged } from './device'

/**
 * Tells the member their device choice won't work for building (D-12, NFR-09), and what to do.
 * Builders get a warning; participants are told it only matters if they decide to build.
 */
export function DeviceFlag({
  device,
  isBuilder,
}: {
  device: DeviceOption | null | undefined
  isBuilder: boolean
}) {
  if (!isFlagged(device)) return null
  const unsupported = device.support === 'unsupported'
  if (!isBuilder) {
    return (
      <Alert variant="info" data-testid="device-flag">
        <AlertTitle>That’s fine for a participant.</AlertTitle>
        <AlertDescription>
          <p>
            Participants use the team page, Miro and design inspiration in a browser, so you don’t
            need to install anything.
          </p>
          <p>If you decide to build with Claude Code: {device.message}</p>
        </AlertDescription>
      </Alert>
    )
  }
  return (
    <Alert variant="warning" data-testid="device-flag">
      <AlertTitle>
        {unsupported
          ? 'Creator won’t run on this device.'
          : 'We can’t promise Creator will run on this device.'}
      </AlertTitle>
      <AlertDescription>
        <p>{device.message}</p>
        <p>Your team leader and event managers will see this answer, so they can help you plan.</p>
      </AlertDescription>
    </Alert>
  )
}
