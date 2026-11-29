import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider, type RouteObject } from 'react-router'
import { afterEach, describe, expect, expectTypeOf, it, vi } from 'vitest'

import type { paths } from '../../api/client'
import { axePage } from '../../test/axe'
import { applyRouteGuards } from './guards'
import { safeNext, signInPath } from './paths'
import { RequireAuth } from './RequireAuth'
import { hasAnyRole, primaryRole, roleLabel, visibleTo } from './roles'
import { ApiError, sendJson, SESSION_QUERY_KEY } from './session'
import { callTo, CSRF, makeUser, problem, signedIn, signedOut, stubApi } from './testing'

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('API contract', () => {
  it('the paths the shell and sign-in pages call are in the OpenAPI document', () => {
    expectTypeOf<paths>().toHaveProperty('/api/auth/session')
    expectTypeOf<paths>().toHaveProperty('/api/auth/sign-in')
    expectTypeOf<paths>().toHaveProperty('/api/auth/sign-in/code')
    expectTypeOf<paths>().toHaveProperty('/api/auth/sign-in/link')
    expectTypeOf<paths>().toHaveProperty('/api/auth/sign-in/link/preview')
    expectTypeOf<paths>().toHaveProperty('/api/auth/sign-out')
    expectTypeOf<paths>().toHaveProperty('/api/auth/me')
  })
})

describe('roles', () => {
  it('no roles means everyone; admins see everything', () => {
    expect(hasAnyRole(null, undefined)).toBe(true)
    expect(hasAnyRole(null, ['event-manager'])).toBe(false)
    expect(hasAnyRole(makeUser(), ['event-manager'])).toBe(false)
    expect(hasAnyRole(makeUser({ roles: ['event-manager'] }), ['event-manager'])).toBe(true)
    expect(hasAnyRole(makeUser({ roles: ['admin'] }), ['anything'])).toBe(true)
  })

  it('an event manager of one event counts as an event manager here', () => {
    const scoped = makeUser({ event_roles: [{ event_id: 'e1', role: 'event-manager' }] })
    expect(hasAnyRole(scoped, ['event-manager'])).toBe(true)
    expect(hasAnyRole(scoped, ['admin'])).toBe(false)
  })

  it('filters lists and labels the main role', () => {
    const items = [{ id: 'a' }, { id: 'b', roles: ['event-manager'] }]
    expect(visibleTo(items, makeUser()).map((i) => i.id)).toEqual(['a'])
    expect(primaryRole(makeUser({ roles: ['admin', 'participant'] }))).toBe('admin')
    expect(roleLabel('event-manager')).toBe('Event manager')
    expect(roleLabel('admin')).toBe('FaithTech admin')
  })
})

describe('next paths', () => {
  it.each([
    ['/teams/1?tab=x', '/teams/1?tab=x'],
    ['https://evil.example', null],
    ['//evil.example', null],
    ['/\\evil.example', null],
    ['/sign-in?next=/x', null],
    ['/a\nb', null],
    [null, null],
  ])('safeNext(%j) is %j', (value, expected) => {
    expect(safeNext(value)).toBe(expected)
  })

  it('builds the sign-in link', () => {
    expect(signInPath('/teams/1')).toBe('/sign-in?next=%2Fteams%2F1')
    expect(signInPath('//evil')).toBe('/sign-in')
  })
})

describe('sendJson', () => {
  it('sends the CSRF token and keeps a new session from the answer', async () => {
    const api = stubApi(signedOut, {
      'POST /api/auth/sign-in/code': () => ({ body: signedIn() }),
    })
    const client = new QueryClient()
    const result = await sendJson(client, 'POST', '/api/auth/sign-in/code', { code: '1' })
    expect(result).toEqual(signedIn())
    expect(callTo(api, '/api/auth/sign-in/code').headers.get('X-CSRF-Token')).toBe(CSRF)
    expect(client.getQueryData(SESSION_QUERY_KEY)).toEqual(signedIn())
  })

  it('a new session drops everything cached for the previous account', async () => {
    stubApi(signedIn(), { 'POST /api/auth/sign-in/code': () => ({ body: signedIn({ id: 'b' }) }) })
    const client = new QueryClient()
    client.setQueryData(['intake', 'team-1', 'members'], { needs: 'private' })
    client.setQueryData(SESSION_QUERY_KEY, signedIn({ id: 'a' }))
    await sendJson(client, 'POST', '/api/auth/sign-in/code', {}, { newSession: true })
    expect(client.getQueryData(['intake', 'team-1', 'members'])).toBeUndefined()
    expect(client.getQueryData(SESSION_QUERY_KEY)).toEqual(signedIn({ id: 'b' }))
  })

  it('an ordinary answer keeps the cache', async () => {
    stubApi(signedIn(), { 'POST /x': () => ({ body: { ok: true } }) })
    const client = new QueryClient()
    client.setQueryData(['teams', 'mine'], [])
    await sendJson(client, 'POST', '/x')
    expect(client.getQueryData(['teams', 'mine'])).toEqual([])
  })

  it('fetches a fresh token and retries once when the token was stale', async () => {
    let calls = 0
    const api = stubApi(signedOut, {
      'POST /x': () => (++calls === 1 ? problem(403, 'csrf_failed') : { body: { ok: true } }),
    })
    const client = new QueryClient()
    client.setQueryData(SESSION_QUERY_KEY, { ...signedOut, csrf_token: 'stale' })
    expect(await sendJson(client, 'POST', '/x')).toEqual({ ok: true })
    expect(callTo(api, '/x', 0).headers.get('X-CSRF-Token')).toBe('stale')
    expect(callTo(api, '/x', 1).headers.get('X-CSRF-Token')).toBe(CSRF)
  })

  it('throws an ApiError with the code the API gave', async () => {
    stubApi(signedOut, { 'POST /x': () => problem(400, 'invalid_code') })
    const error = await sendJson(new QueryClient(), 'POST', '/x').catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ status: 400, code: 'invalid_code' })
  })
})

function renderRoutes(routes: RouteObject[], path: string) {
  const router = createMemoryRouter(
    [...routes, { path: 'sign-in', element: <h1>Sign-in page</h1> }],
    { initialEntries: [path] },
  )
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = render(
    <QueryClientProvider client={client}>
      <main>
        <RouterProvider router={router} />
      </main>
    </QueryClientProvider>,
  )
  return { router, ...view }
}

describe('route guard', () => {
  it('sends signed-out people to sign in with the page to come back to', async () => {
    stubApi(signedOut)
    const { router } = renderRoutes(
      [{ path: 'secret', element: <RequireAuth>secret</RequireAuth> }],
      '/secret?x=1',
    )
    expect(await screen.findByRole('heading', { name: 'Sign-in page' })).toBeInTheDocument()
    expect(router.state.location.search).toBe('?next=%2Fsecret%3Fx%3D1')
  })

  it('shows the page to signed-in people with the role, and explains otherwise', async () => {
    stubApi(signedIn())
    const { container } = renderRoutes(
      [
        { path: 'mine', element: <RequireAuth>my page</RequireAuth> },
        { path: 'ops', element: <RequireAuth roles={['event-manager']}>ops page</RequireAuth> },
      ],
      '/ops',
    )
    expect(await screen.findByRole('heading', { name: "You can't open this page" })).toBeVisible()
    expect(screen.queryByText('ops page')).not.toBeInTheDocument()
    expect(await axePage(container)).toHaveNoViolations()
  })

  it('offers to try again when the API does not answer', async () => {
    stubApi(signedOut, { 'GET /api/auth/session': () => problem(503, 'down') })
    renderRoutes([{ path: 'mine', element: <RequireAuth>my page</RequireAuth> }], '/mine')
    // useSession retries once (about a second) before giving up.
    expect(await screen.findByRole('alert', {}, { timeout: 5000 })).toHaveTextContent(
      "We couldn't check that you're signed in.",
    )
    stubApi(signedIn())
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByText('my page')).toBeInTheDocument()
  })

  it('applies route handles and nav roles, and leaves other routes public', async () => {
    function Page() {
      return <p>component page</p>
    }
    const guarded = applyRouteGuards(
      [
        { index: true, element: <p>home</p> },
        { path: 'account', element: <p>account</p>, handle: { auth: {} } },
        { path: 'console', Component: Page },
        {
          path: 'events',
          element: <p>events</p>,
          children: [{ path: 'new', element: <p>new</p>, handle: { auth: { roles: ['x'] } } }],
        },
      ],
      [{ id: 'console', label: 'Console', to: '/console', order: 1, roles: ['event-manager'] }],
    )
    const [home, account, console, events] = guarded
    expect(home?.element).toEqual(<p>home</p>)
    expect(account?.element).toEqual(
      <RequireAuth roles={undefined}>
        <p>account</p>
      </RequireAuth>,
    )
    expect(console?.Component).toBeUndefined()
    expect(console?.element).toEqual(
      <RequireAuth roles={['event-manager']}>
        <Page />
      </RequireAuth>,
    )
    expect(events?.element).toEqual(<p>events</p>)
    expect(events?.children?.[0]?.element).toEqual(
      <RequireAuth roles={['x']}>
        <p>new</p>
      </RequireAuth>,
    )

    stubApi(signedIn({ roles: ['event-manager'] }))
    renderRoutes(guarded, '/console')
    expect(await screen.findByText('component page')).toBeInTheDocument()
  })

  it('fails closed for lazy pages and layout routes without a page', async () => {
    const guarded = applyRouteGuards(
      [
        {
          path: 'later',
          handle: { auth: { roles: ['event-manager'] } },
          lazy: () => Promise.resolve({ Component: () => <p>lazy page</p> }),
        },
        {
          path: 'area',
          handle: { auth: {} },
          children: [{ index: true, element: <p>area page</p> }],
        },
      ],
      [],
    )
    stubApi(signedIn())
    const first = renderRoutes(guarded, '/later')
    expect(await screen.findByRole('heading', { name: "You can't open this page" })).toBeVisible()
    expect(screen.queryByText('lazy page')).not.toBeInTheDocument()
    first.unmount()

    stubApi(signedOut)
    renderRoutes(guarded, '/area')
    expect(await screen.findByRole('heading', { name: 'Sign-in page' })).toBeInTheDocument()
    expect(screen.queryByText('area page')).not.toBeInTheDocument()

    expect(() =>
      applyRouteGuards(
        [
          {
            path: 'x',
            handle: { auth: {} },
            lazy: { Component: () => Promise.resolve(() => null) },
          },
        ],
        [],
      ),
    ).toThrow(/lazy\(\) function/)
  })
})
