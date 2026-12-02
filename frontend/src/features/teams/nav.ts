import { UsersIcon } from 'lucide-react'

import type { NavItem } from '../../app/nav'

/** Every signed-in person is a participant, so this shows once you're signed in. */
export const nav: NavItem = {
  id: 'teams',
  label: 'Your teams',
  to: '/teams',
  order: 10,
  icon: UsersIcon,
  roles: ['participant'],
}
