import type { NavItem } from '../../app/nav'

/** The gallery is a design-system page for the team: linked in dev builds only. */
export function galleryNav(dev: boolean): NavItem[] {
  return dev ? [{ id: 'gallery', label: 'Components', to: '/gallery', order: 90 }] : []
}

export const nav: NavItem[] = galleryNav(import.meta.env.DEV)
