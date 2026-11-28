import { createBrowserRouter, type RouteObject } from 'react-router'

import { AppLayout } from './AppLayout'
import { applyRouteGuards } from './auth/guards'
import { navItems } from './nav'
import { NotFound } from './NotFound'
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
      children: [
        ...applyRouteGuards(collectFeatureRoutes(modules), navItems),
        { path: '*', element: <NotFound /> },
      ],
    },
  ]
}

export function createAppRouter() {
  return createBrowserRouter(buildRoutes())
}
