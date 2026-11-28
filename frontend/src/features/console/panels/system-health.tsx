import { HealthStatus } from '../../health/HealthStatus'
import type { ConsolePanel } from '../registry'

export const panel: ConsolePanel = {
  id: 'system-health',
  title: 'System health',
  order: 0,
  Component: HealthStatus,
}
