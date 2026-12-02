import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { makeTeam } from '../features/teams/testing'
import { signedIn, signedOut, stubApi } from './auth/testing'
import { buildRoutes } from './router'
import type { FeatureRoutesModule } from './routes'

/** The app's own route modules (as `router.tsx` reads them), so a test can add one. */
function featureModules() {
  return import.meta.glob<FeatureRoutesModule>('../features/*/routes.tsx', { eager: true })
}

let router: ReturnType<typeof createMemoryRouter> | undefined

function renderAt(path: string, extra: Record<string, FeatureRoutesModule> = {}) {
  const modules = { ...featureModules(), ...extra }
  router = createMemoryRouter(buildRoutes(modules), { initialEntries: [path] })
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
  it('home is the landing page for visitors', async () => {
    renderAt('/')
    expect(
      await screen.findByRole('heading', { level: 1, name: /Your build night toolbox/ }),
    ).toBeInTheDocument()
  })

  it('the status page is for admins, at /status', async () => {
    stubApi(signedIn({ roles: ['admin', 'participant'] }))
    renderAt('/status')
    expect(await screen.findByText('API: healthy · DB: connected')).toBeInTheDocument()
  })

  it('the status page is closed to everyone else', async () => {
    stubApi(signedIn({ roles: ['event-manager', 'participant'] }))
    renderAt('/status')
    expect(await screen.findByRole('heading', { name: "You can't open this page" })).toBeVisible()
  })

  it('a page that crashes shows a friendly error inside the shell, and reports it', async () => {
    const reported = vi.fn()
    window.addEventListener('error', reported)
    const errorLog = vi.spyOn(console, 'error').mockImplementation(() => undefined)
    function Broken(): never {
      throw new Error('boom')
    }
    renderAt('/broken', {
      '../features/zz/routes.tsx': { routes: [{ path: 'broken', element: <Broken /> }] },
    })
    expect(await screen.findByRole('heading', { name: 'This page stopped working' })).toBeVisible()
    expect(screen.getByRole('button', { name: 'Try again' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Go home' })).toHaveAttribute('href', '/')
    // Still inside the shell: the public top bar is there.
    expect(screen.getByRole('banner')).toBeInTheDocument()
    await waitFor(() => {
      expect(reported).toHaveBeenCalledOnce()
    })
    window.removeEventListener('error', reported)
    errorLog.mockRestore()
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

  it('unknown paths show a friendly not-found page with a way back', async () => {
    renderAt('/no/such/page')
    expect(await screen.findByRole('heading', { name: 'Page not found' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Go home' })).toHaveAttribute('href', '/')
  })
})
