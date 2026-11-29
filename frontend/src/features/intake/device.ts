import type { DeviceOption } from './api'

/** True when the device needs a flag: Creator won't run on it, or we can't promise it will. */
export function isFlagged(device: DeviceOption | null | undefined): device is DeviceOption {
  return Boolean(device && device.support !== 'supported')
}
