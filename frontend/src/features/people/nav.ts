import { UsersRoundIcon } from 'lucide-react'

import type { NavItem } from '../../app/nav'

export const nav: NavItem = {
  id: 'people',
  label: 'People and roles',
  to: '/admin/people',
  order: 65,
  group: 'admin',
  icon: UsersRoundIcon,
  roles: ['admin'],
}
