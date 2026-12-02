import { createBrowserRouter, type RouteObject } from 'react-router'

import { AppLayout } from './AppLayout'
import { applyRouteGuards } from './auth/guards'
import { navItems } from './nav'
import { NotFound } from './NotFound'
import { RootError, RouteError } from './RouteError'
import { collectFeatureRoutes, type FeatureRoutesModule } from './routes'

const featureModules = import.meta.glob<FeatureRoutesModule>('../features/*/routes.tsx', {
  eager: true,
})

export function buildRoutes(
  modules: Record<string, FeatureRoutesModule> = featureModules,
): RouteObject[] {
  return [
    {
      path: '/',
      element: <AppLayout />,
      // The shell itself failed: a bare page.
      errorElement: <RootError />,
      children: [
        {
          // A page failed: the error shows inside the shell, so the nav still works.
          errorElement: <RouteError />,
          children: [
            ...applyRouteGuards(collectFeatureRoutes(modules), navItems),
            { path: '*', element: <NotFound /> },
          ],
        },
      ],
    },
  ]
}

export function createAppRouter() {
  return createBrowserRouter(buildRoutes())
}
