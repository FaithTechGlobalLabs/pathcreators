import type { RouteObject } from 'react-router'

/**
 * Frontend route extension point.
 *
 * Every feature that has pages adds `src/features/<feature>/routes.tsx` exporting
 * `routes: RouteObject[]`. They are picked up with `import.meta.glob` in `router.tsx`,
 * so no central route list is edited. Paths are relative to the app shell, e.g.
 * `{ path: 'events/:eventId', element: <EventPage /> }`.
 */
export interface FeatureRoutesModule {
  routes?: RouteObject[]
}

function routeKey(route: RouteObject): string | undefined {
  if (route.index) return '(index)'
  return route.path?.replace(/^\/+/, '')
}

/** Flatten feature route modules (sorted by file path) and reject clashing top-level paths. */
export function collectFeatureRoutes(modules: Record<string, FeatureRoutesModule>): RouteObject[] {
  const seen = new Map<string, string>()
  const routes: RouteObject[] = []
  for (const file of Object.keys(modules).sort()) {
    for (const route of modules[file]?.routes ?? []) {
      const key = routeKey(route)
      if (key !== undefined) {
        const owner = seen.get(key)
        if (owner) {
          throw new Error(`Route "${key}" is declared by both ${owner} and ${file}`)
        }
        seen.set(key, file)
      }
      routes.push(route)
    }
  }
  return routes
}
