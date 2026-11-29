import type { RouteObject } from 'react-router'

import type { AuthHandle } from '../../app/auth/guards'
import { TeamPage } from './TeamPage'

/** Signed-in only. The API decides who may see which team (members, event managers, admins). */
const signedIn: AuthHandle = { auth: {} }

export const routes: RouteObject[] = [
  { path: 'teams/:teamId', element: <TeamPage />, handle: signedIn },
]
