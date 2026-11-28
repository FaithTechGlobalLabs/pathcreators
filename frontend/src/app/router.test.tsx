import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { healthyResponse, stubFetch } from '../test/utils'
import { buildRoutes } from './router'

function renderAt(path: string) {
  const router = createMemoryRouter(buildRoutes(), { initialEntries: [path] })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  stubFetch(healthyResponse)
})
afterEach(() => {
  vi.unstubAllGlobals()
})

describe('app routes (auto-registered from src/features/*/routes.tsx)', () => {
  it('home shows the API health read through the database', async () => {
    renderAt('/')
    expect(await screen.findByText('API: healthy · DB: connected')).toBeInTheDocument()
  })

  it('team page renders registered sections', () => {
    renderAt('/teams/team-123')
    expect(screen.getByRole('heading', { name: 'Getting started' })).toBeInTheDocument()
  })

  it('console renders registered panels', async () => {
    renderAt('/console')
    expect(screen.getByRole('heading', { name: 'System health' })).toBeInTheDocument()
    expect(await screen.findByText('API: healthy · DB: connected')).toBeInTheDocument()
  })

  it('unknown paths show a friendly not-found page', () => {
    renderAt('/no/such/page')
    expect(screen.getByRole('heading', { name: 'Page not found' })).toBeInTheDocument()
  })
})
