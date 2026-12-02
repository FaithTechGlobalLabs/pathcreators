import type { RouteObject } from 'react-router'

import { AUTH_LAYOUT_HANDLE } from '../auth/layout'
import { InvitePage } from './InvitePage'

/** `/invite#token=…`: set up an account, or choose a new password, from an invite link (X-8). */
export const routes: RouteObject[] = [
  { path: 'invite', element: <InvitePage />, handle: AUTH_LAYOUT_HANDLE },
]
