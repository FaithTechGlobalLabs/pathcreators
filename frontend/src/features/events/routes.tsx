import type { RouteObject } from 'react-router'

import type { AuthHandle } from '../../app/auth/guards'
import { EditEventPage, NewEventPage } from './EventFormPages'
import { EventPage } from './EventPage'
import { EventsPage } from './EventsPage'

/** Event managers (of any event) and admins. The API decides which events each may touch. */
const managers: AuthHandle = { auth: { roles: ['event-manager'] } }

export const routes: RouteObject[] = [
  {
    path: 'events',
    handle: managers,
    children: [
      { index: true, element: <EventsPage /> },
      { path: 'new', element: <NewEventPage /> },
      { path: ':eventId', element: <EventPage /> },
      { path: ':eventId/edit', element: <EditEventPage /> },
    ],
  },
]
