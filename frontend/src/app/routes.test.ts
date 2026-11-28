import { describe, expect, it } from 'vitest'

import { collectFeatureRoutes } from './routes'

describe('collectFeatureRoutes', () => {
  it('collects routes from every feature module in file order', () => {
    const routes = collectFeatureRoutes({
      '../features/zeta/routes.tsx': { routes: [{ path: 'zeta' }] },
      '../features/alpha/routes.tsx': { routes: [{ index: true }, { path: 'alpha' }] },
      '../features/empty/routes.tsx': {},
    })
    expect(routes.map((r) => (r.index ? '(index)' : r.path))).toEqual(['(index)', 'alpha', 'zeta'])
  })

  it('rejects two features claiming the same path', () => {
    expect(() =>
      collectFeatureRoutes({
        '../features/a/routes.tsx': { routes: [{ path: 'events' }] },
        '../features/b/routes.tsx': { routes: [{ path: '/events' }] },
      }),
    ).toThrow(/declared by both/)
  })
})
