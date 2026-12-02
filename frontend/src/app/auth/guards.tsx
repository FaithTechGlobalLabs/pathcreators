import type { ReactNode } from 'react'
import { Outlet, type RouteObject } from 'react-router'

import type { NavItem } from '../nav'

import { RequireAuth } from './RequireAuth'

/**
 * Who may open a route. A feature declares it on the route:
 *
 *   { path: 'events/new', element: <NewEvent />, handle: { auth: { roles: ['event-manager'] } } }
 *   { path: 'account', element: <Account />, handle: { auth: {} } }   // any signed-in person
 *
 * A route a nav item points at also takes that item's `roles`, so a link hidden from you is
 * also a page closed to you. Routes with neither stay public.
 */
export interface RouteAuth {
  roles?: readonly string[]
}

export interface AuthHandle {
  auth?: RouteAuth
}

function topPath(route: RouteObject): string | undefined {
  if (route.index) return ''
  return route.path?.replace(/^\/+|\/+$/g, '')
}

function navRoles(route: RouteObject, items: readonly NavItem[]): readonly string[] | undefined {
  const path = topPath(route)
  if (path === undefined) return undefined
  const roles = items
    .filter((item) => item.roles && !item.linkOnly && item.to.replace(/^\/+|\/+$/g, '') === path)
    .flatMap((item) => item.roles ?? [])
  return roles.length ? roles : undefined
}

/** Wrap every route that needs sign-in (or a role) in `RequireAuth`. */
export function applyRouteGuards(
  routes: readonly RouteObject[],
  items: readonly NavItem[],
): RouteObject[] {
  return routes.map((original) => {
    // Nested routes declare their own `handle.auth`; nav items only point at top-level pages.
    const route = original.children
      ? { ...original, children: applyRouteGuards(original.children, []) }
      : original
    const handle = route.handle as AuthHandle | undefined
    const fromNav = navRoles(route, items)
    const auth: RouteAuth | undefined = handle?.auth ?? (fromNav ? { roles: fromNav } : undefined)
    if (!auth) return route
    const { Component, element, lazy, ...rest } = route
    const guard = (page: ReactNode) => <RequireAuth roles={auth.roles}>{page}</RequireAuth>
    if (lazy) {
      // Fail closed: a lazily loaded page is wrapped once it arrives. The object form of
      // `lazy` loads properties separately and can't be wrapped, so it is refused.
      if (typeof lazy !== 'function') {
        throw new Error(
          `Route "${route.path ?? '(index)'}" needs sign-in: use a lazy() function, not an object`,
        )
      }
      return {
        ...rest,
        lazy: async () => {
          const loaded = await lazy()
          const { Component: Loaded, element: loadedElement, ...props } = loaded
          const page = loadedElement ?? (Loaded ? <Loaded /> : <Outlet />)
          return { ...props, element: guard(page) }
        },
      }
    }
    // A layout route without its own page still guards everything below it.
    const page = element ?? (Component ? <Component /> : <Outlet />)
    return { ...rest, element: guard(page) }
  })
}
