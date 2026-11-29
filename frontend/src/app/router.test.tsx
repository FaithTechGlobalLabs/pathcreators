import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { makeTeam } from '../features/teams/testing'
import { signedIn, signedOut, stubApi } from './auth/testing'
import { buildRoutes } from './router'

let router: ReturnType<typeof createMemoryRouter> | undefined

function renderAt(path: string) {
  router = createMemoryRouter(buildRoutes(), { initialEntries: [path] })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  stubApi(signedOut)
})
afterEach(() => {
  vi.unstubAllGlobals()
})

describe('app routes (auto-registered from src/features/*/routes.tsx)', () => {
  it('home shows the API health read through the database', async () => {
    renderAt('/')
    expect(await screen.findByText('API: healthy · DB: connected')).toBeInTheDocument()
  })

  it('team page renders registered sections', async () => {
    // The team page needs sign-in (E04.S3) and loads its team before the sections.
    stubApi(signedIn(), {
      'GET /api/teams/team-123': () => ({ body: makeTeam({ id: 'team-123' }) }),
    })
    renderAt('/teams/team-123')
    expect(await screen.findByRole('heading', { name: 'Getting started' })).toBeInTheDocument()
  })

  it('console renders registered panels for an event manager', async () => {
    stubApi(signedIn({ roles: ['event-manager', 'participant'] }))
    renderAt('/console')
    expect(await screen.findByRole('heading', { name: 'System health' })).toBeInTheDocument()
    expect(await screen.findByText('API: healthy · DB: connected')).toBeInTheDocument()
  })

  it('an event manager of a single event can open the console', async () => {
    stubApi(signedIn({ event_roles: [{ event_id: 'e1', role: 'event-manager' }] }))
    renderAt('/console')
    expect(await screen.findByRole('heading', { name: 'System health' })).toBeInTheDocument()
  })

  it('the console is closed to people without its nav role', async () => {
    stubApi(signedIn())
    renderAt('/console')
    expect(await screen.findByRole('heading', { name: "You can't open this page" })).toBeVisible()
    expect(screen.queryByRole('heading', { name: 'System health' })).not.toBeInTheDocument()
  })

  it('signed-out people are sent to sign in, and come back afterwards', async () => {
    renderAt('/console')
    expect(await screen.findByRole('heading', { name: 'Sign in to PathCreators' })).toBeVisible()
    expect(router?.state.location.pathname).toBe('/sign-in')
    expect(router?.state.location.search).toBe('?next=%2Fconsole')
  })

  it('the account page needs sign-in', async () => {
    renderAt('/account')
    expect(await screen.findByRole('heading', { name: 'Sign in to PathCreators' })).toBeVisible()
  })

  it('unknown paths show a friendly not-found page', () => {
    renderAt('/no/such/page')
    expect(screen.getByRole('heading', { name: 'Page not found' })).toBeInTheDocument()
  })
})
