import { PaletteIcon } from 'lucide-react'

import type { NavItem } from '../../app/nav'

/**
 * The gallery is a design-system page for the team: linked in dev builds only, and only for
 * admins (C-18). The page itself stays reachable by its address.
 */
export function galleryNav(dev: boolean): NavItem[] {
  return dev
    ? [
        {
          id: 'gallery',
          label: 'Components',
          to: '/gallery',
          order: 90,
          group: 'admin',
          icon: PaletteIcon,
          roles: ['admin'],
          linkOnly: true,
        },
      ]
    : []
}

export const nav: NavItem[] = galleryNav(import.meta.env.DEV)
