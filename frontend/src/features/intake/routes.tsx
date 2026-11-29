import type { RouteObject } from 'react-router'

import type { AuthHandle } from '../../app/auth/guards'
import { IntakeWizard } from './IntakeWizard'

/** Signed-in only. The API decides whose intake you can open (your own, on your team). */
const signedIn: AuthHandle = { auth: {} }

export const routes: RouteObject[] = [
  { path: 'teams/:teamId/intake', element: <IntakeWizard />, handle: signedIn },
]
