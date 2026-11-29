import type { RouteObject } from 'react-router'

import { AccountDeletedPage } from './AccountDeletedPage'

/** The "Your data" section itself lives on the account page (features/auth/AccountPage). */
export const routes: RouteObject[] = [{ path: 'account-deleted', element: <AccountDeletedPage /> }]
