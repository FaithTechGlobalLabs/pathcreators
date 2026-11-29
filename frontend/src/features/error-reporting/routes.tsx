import type { RouteObject } from 'react-router'

import { initErrorReporting } from './init'

// Feature-level init: this module is loaded eagerly with every feature's routes
// (src/app/router.tsx), so error reporting starts with the app without editing the shell.
// It has no pages. Production builds only: dev servers and tests never report.
if (import.meta.env.PROD) {
  void initErrorReporting()
}

export const routes: RouteObject[] = []
