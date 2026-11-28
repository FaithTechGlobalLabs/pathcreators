import { describe, expectTypeOf, it } from 'vitest'

import type { DatabaseState, HealthResponse } from '../features/health/api'
import type { paths, Schemas } from './client'

// Type-level contract checks, enforced by `tsc` (just lint): the UI's types are the
// generated ones, and the paths it calls exist in the backend's OpenAPI document.
describe('API contract', () => {
  it('the health feature uses the generated types', () => {
    expectTypeOf<HealthResponse>().toEqualTypeOf<Schemas['HealthResponse']>()
    expectTypeOf<DatabaseState>().toEqualTypeOf<Schemas['DatabaseState']>()
  })

  it('the health endpoint is in the OpenAPI paths', () => {
    expectTypeOf<paths>().toHaveProperty('/api/health')
  })
})
