import type { RouteObject } from 'react-router'

import type { AuthHandle } from '../../app/auth/guards'
import { AccountPage } from './AccountPage'
import { AUTH_LAYOUT_HANDLE } from './layout'
import { LinkConfirmPage } from './LinkConfirmPage'
import { SignInPage } from './SignInPage'

const signedIn: AuthHandle = { auth: {} }

/** Sign-in pages bring their own layout (`AuthLayout`); the account page sits in the app shell. */
export const routes: RouteObject[] = [
  { path: 'sign-in', element: <SignInPage />, handle: AUTH_LAYOUT_HANDLE },
  { path: 'sign-in/link', element: <LinkConfirmPage />, handle: AUTH_LAYOUT_HANDLE },
  { path: 'account', element: <AccountPage />, handle: signedIn },
]
