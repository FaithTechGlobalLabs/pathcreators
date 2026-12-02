import type { ConsolePanel } from '../registry'
import { AuditLogSection } from './_audit-log-view'

/** Console section "Audit log" (E12.S2, OPS-03): who changed what, as a timeline. */
export const panel: ConsolePanel = {
  id: 'audit-log',
  title: 'Audit log',
  order: 0,
  section: 'audit',
  Component: AuditLogSection,
}
