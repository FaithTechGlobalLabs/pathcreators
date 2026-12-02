import type { RouteObject } from 'react-router'

import { HealthPage } from './HealthPage'

/** /status: for admins (its nav item's `roles` close it to everyone else). */
export const routes: RouteObject[] = [{ path: 'status', element: <HealthPage /> }]
