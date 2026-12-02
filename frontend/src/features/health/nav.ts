import { ActivityIcon } from 'lucide-react'

import type { NavItem } from '../../app/nav'

export const nav: NavItem = {
  id: 'status',
  label: 'System status',
  to: '/status',
  order: 80,
  group: 'admin',
  icon: ActivityIcon,
  roles: ['admin'],
}
