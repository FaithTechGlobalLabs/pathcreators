import type { RouteObject } from 'react-router'

import { BuildStoryPage } from './BuildStoryPage'

/** Public: no `handle.auth` and no nav item with roles, so anyone can open it. */
export const routes: RouteObject[] = [{ path: 'built-with-ai', element: <BuildStoryPage /> }]
