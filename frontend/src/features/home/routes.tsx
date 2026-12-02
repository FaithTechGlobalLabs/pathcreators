import type { RouteObject } from 'react-router'

import type { ShellHandle } from '../../app/AppLayout'
import { HomePage } from './HomePage'
import { PrivacyPage } from './PrivacyPage'

/** `/` lays out its own full-width bands when signed out (the landing page). */
const landing: ShellHandle = { fullBleed: true }
const publicPage: ShellHandle = { shell: 'public' }

export const routes: RouteObject[] = [
  { index: true, element: <HomePage />, handle: landing },
  { path: 'privacy', element: <PrivacyPage />, handle: publicPage },
]
