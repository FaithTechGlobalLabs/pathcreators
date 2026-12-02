import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { axe } from '../../test/axe'
import { healthyResponse, stubFetch } from '../../test/utils'
import { HealthPage } from './HealthPage'

afterEach(() => {
  vi.unstubAllGlobals()
})

function renderStatus() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const router = createMemoryRouter([{ path: '/status', element: <HealthPage /> }], {
    initialEntries: ['/status'],
  })
  return render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  )
}

describe('HealthPage (/status)', () => {
  it('names the page, shows the health pill and the version details', async () => {
    stubFetch(healthyResponse)
    const { container } = renderStatus()
    expect(screen.getByRole('heading', { level: 1, name: 'System status' })).toBeInTheDocument()
    expect(await screen.findByText('API: healthy · DB: connected')).toBeInTheDocument()
    expect(await screen.findByText('Version')).toBeInTheDocument()
    expect(screen.getByRole('navigation', { name: 'Breadcrumb' })).toBeInTheDocument()
    expect(await axe(container)).toHaveNoViolations()
  })

  it('says so when the API cannot be reached', async () => {
    stubFetch({}, 502)
    renderStatus()
    expect(await screen.findByText('API: unreachable · DB: unknown')).toBeInTheDocument()
    expect(screen.getByText(/didn’t answer/)).toBeInTheDocument()
  })
})
