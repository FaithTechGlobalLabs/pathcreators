import { Navigate, useLocation, type RouteObject } from 'react-router'

import { BuildStoryPage } from './BuildStoryPage'

/** Where the page lives. Linked from the home and sign-in pages. */
export const BUILD_STORY_PATH = '/how-this-was-built'
/** Its first address, kept so links already shared still work. */
export const LEGACY_BUILD_STORY_PATH = '/built-with-ai'

/** Sends the old address to the new one, keeping any section (#credits) or query. */
function LegacyRedirect() {
  const { search, hash } = useLocation()
  return <Navigate to={{ pathname: BUILD_STORY_PATH, search, hash }} replace />
}

/** Public: no `handle.auth` and no nav item with roles, so anyone can open it. */
export const routes: RouteObject[] = [
  { path: BUILD_STORY_PATH.slice(1), element: <BuildStoryPage /> },
  { path: LEGACY_BUILD_STORY_PATH.slice(1), element: <LegacyRedirect /> },
]
