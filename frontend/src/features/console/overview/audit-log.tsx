import type { ConsolePanel } from '../registry'
import { AuditLogSection } from './_audit-log-view'

/** The console's audit log viewer, after the overview's other sections (E12.S2, OPS-03). */
export const panel: ConsolePanel = {
  id: 'audit-log',
  title: 'Audit log',
  order: 90,
  area: 'overview',
  Component: AuditLogSection,
}
