import { createBrowserRouter, type RouteObject } from 'react-router'

import { AppLayout } from './AppLayout'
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
      children: [...collectFeatureRoutes(modules), { path: '*', element: <NotFound /> }],
    },
  ]
}

export function createAppRouter() {
  return createBrowserRouter(buildRoutes())
}
