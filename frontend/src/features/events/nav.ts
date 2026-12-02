import { CalendarIcon } from 'lucide-react'

import type { NavItem } from '../../app/nav'

export const nav: NavItem = {
  id: 'events',
  label: 'Events',
  to: '/events',
  order: 40,
  group: 'manage',
  icon: CalendarIcon,
  roles: ['event-manager'],
}
