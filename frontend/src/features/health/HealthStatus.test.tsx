import { screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { healthyResponse, renderWithQuery, stubFetch } from '../../test/utils'
import { HealthStatus } from './HealthStatus'

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('HealthStatus', () => {
  it('shows a healthy API and a connected database', async () => {
    const fetchMock = stubFetch(healthyResponse)
    renderWithQuery(<HealthStatus />)
    expect(await screen.findByText('API: healthy · DB: connected')).toBeInTheDocument()
    expect(fetchMock).toHaveBeenCalledWith('/api/health', expect.anything())
  })

  it('shows a degraded API when the database is down', async () => {
    stubFetch({ ...healthyResponse, status: 'degraded', database: { status: 'unavailable' } })
    renderWithQuery(<HealthStatus />)
    expect(await screen.findByText('API: degraded · DB: unavailable')).toBeInTheDocument()
  })

  it('says so when the API cannot be reached', async () => {
    stubFetch({}, 502)
    renderWithQuery(<HealthStatus />)
    expect(await screen.findByText('API: unreachable · DB: unknown')).toBeInTheDocument()
  })
})
