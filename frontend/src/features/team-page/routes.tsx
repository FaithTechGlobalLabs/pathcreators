import type { RouteObject } from 'react-router'

import { TeamPage } from './TeamPage'

export const routes: RouteObject[] = [{ path: 'teams/:teamId', element: <TeamPage /> }]
