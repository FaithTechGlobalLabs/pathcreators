import { HouseIcon } from 'lucide-react'

import type { NavItem } from '../../app/nav'

export const nav: NavItem = {
  id: 'home',
  label: 'Home',
  to: '/',
  order: 0,
  end: true,
  icon: HouseIcon,
}
