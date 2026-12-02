import { BotIcon } from 'lucide-react'

import type { NavItem } from '../../app/nav'

export const nav: NavItem = {
  id: 'ai-gateway',
  label: 'AI gateway',
  to: '/admin/ai-gateway',
  order: 70,
  group: 'admin',
  icon: BotIcon,
  roles: ['admin'],
}
