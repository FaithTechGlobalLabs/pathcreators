import type { RouteObject } from 'react-router'

import type { AuthHandle } from '../../app/auth/guards'
import { JoinPage } from './JoinPage'
import { MyTeamsPage } from './MyTeamsPage'
import { RegisterTeamPage } from './RegisterTeamPage'

const signedIn: AuthHandle = { auth: {} }

/**
 * `/teams` and `/teams/register/:eventId` need sign-in. `/join` handles sign-in itself: it shows
 * what the invite is for first, then sends signed-out people to sign in and back.
 * The team page itself (`/teams/:teamId`) belongs to features/team-page.
 */
export const routes: RouteObject[] = [
  {
    path: 'teams',
    handle: signedIn,
    children: [
      { index: true, element: <MyTeamsPage /> },
      { path: 'register/:eventId', element: <RegisterTeamPage /> },
    ],
  },
  { path: 'join', element: <JoinPage /> },
]
