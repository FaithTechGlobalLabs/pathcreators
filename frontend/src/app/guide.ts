import type { HomeRole } from '../features/home/api'

/**
 * The user guide (docs/guide), served as static pages at /guide/ next to the app
 * (frontend/scripts/guide-plugin.ts, frontend/docker/nginx.conf). Link to it with a plain
 * `<a href>`: it isn't a route of the app.
 */
export const GUIDE_URL = '/guide/'

/** The tutorial for each home role: what a person in that role does, start to finish. */
const TUTORIALS: Record<HomeRole, string | null> = {
  admin: 'admin',
  manager: 'organiser',
  leader: 'team-leader',
  builder: 'builder',
  participant: 'team-member',
  // Not on a team yet: the guide's start page lets them pick.
  newcomer: null,
}

/** Where "Help guide" goes for someone: their role's tutorial, or the guide's start page. */
export function guideHref(role: HomeRole | null | undefined): string {
  const tutorial = role ? TUTORIALS[role] : null
  return tutorial ? `${GUIDE_URL}tutorials/${tutorial}.html` : GUIDE_URL
}

/** A how-to page of the guide, e.g. `guidePage('how-to/team-member/ask-for-help')`. */
export function guidePage(page: string): string {
  return `${GUIDE_URL}${page}.html`
}
