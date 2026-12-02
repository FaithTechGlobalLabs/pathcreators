import type { RouteObject } from 'react-router'

import { PeoplePage } from './PeoplePage'

export const routes: RouteObject[] = [
  { path: 'admin/people', element: <PeoplePage />, handle: { auth: { roles: ['admin'] } } },
]
