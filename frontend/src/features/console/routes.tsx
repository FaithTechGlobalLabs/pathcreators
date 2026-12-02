import { Navigate, type RouteObject } from 'react-router'

import type { AuthHandle } from '../../app/auth/guards'
import { Console, ConsoleSection } from './Console'
import { consoleSections } from './sections'

const managers: AuthHandle = { auth: { roles: ['event-manager'] } }

/** /console and one route per section (`sections.ts`): /console/teams, /console/help, … */
export const routes: RouteObject[] = [
  {
    path: 'console',
    element: <Console />,
    handle: managers,
    children: [
      ...consoleSections.map((s): RouteObject =>
        s.route === ''
          ? { index: true, element: <ConsoleSection section={s.id} /> }
          : { path: s.route, element: <ConsoleSection section={s.id} /> },
      ),
      { path: '*', element: <Navigate to="/console" replace /> },
    ],
  },
]
