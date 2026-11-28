import type { RouteObject } from 'react-router'

import type { AuthHandle } from '../../app/auth/guards'
import { AccountPage } from './AccountPage'
import { LinkConfirmPage } from './LinkConfirmPage'
import { SignInPage } from './SignInPage'

const signedIn: AuthHandle = { auth: {} }

export const routes: RouteObject[] = [
  { path: 'sign-in', element: <SignInPage /> },
  { path: 'sign-in/link', element: <LinkConfirmPage /> },
  { path: 'account', element: <AccountPage />, handle: signedIn },
]
