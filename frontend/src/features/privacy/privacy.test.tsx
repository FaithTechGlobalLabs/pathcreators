import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { applyRouteGuards } from '../../app/auth/guards'
import { callTo, CSRF, signedIn, signedOut, stubApi, type Reply } from '../../app/auth/testing'
import { axe, axePage } from '../../test/axe'
import { routes as authRoutes } from '../auth/routes'
import { REVOKE_AFTER_MS, saveAsFile } from './api'
import { routes } from './routes'

const createObjectURL = vi.fn(() => 'blob:x')
const revokeObjectURL = vi.fn()
const clickLink = vi.fn()
const canDelete = (): Reply => ({ body: { can_delete: true, blockers: [] } })

beforeEach(() => {
  // jsdom has no object URLs: the download makes one for the file.
  URL.createObjectURL = createObjectURL
  URL.revokeObjectURL = revokeObjectURL
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(clickLink)
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  clickLink.mockClear()
  createObjectURL.mockClear()
  revokeObjectURL.mockClear()
})

/** The POSTs to `/api/privacy/me/deletion` (the same path also answers the GET check). */
function deletions(api: ReturnType<typeof stubApi>) {
  return api.mock.calls
    .filter(([input]) => typeof input === 'string' && input.endsWith('/api/privacy/me/deletion'))
    .filter(([, init]) => init?.method === 'POST')
    .map(([, init]) => ({
      body: typeof init?.body === 'string' ? (JSON.parse(init.body) as unknown) : undefined,
      headers: new Headers(init?.headers),
    }))
}

function renderAt(path: string) {
  const router = createMemoryRouter(
    [
      ...applyRouteGuards([...authRoutes, ...routes], []),
      { index: true, element: <h1>Home page</h1> },
      { path: 'teams/:id', element: <h1>Team page</h1> },
    ],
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
  return { router, client, ...view }
}

describe('your data, on the account page', () => {
  it('downloads everything PathCreators keeps about you as a file', async () => {
    const api = stubApi(signedIn(), {
      'GET /api/privacy/me/deletion': canDelete,
      'POST /api/privacy/me/export': () => ({ body: { format: 'pathcreators.personal-data/1' } }),
    })
    const { container } = renderAt('/account')
    expect(await screen.findByRole('heading', { name: 'Your data' })).toBeVisible()
    expect(await axePage(container)).toHaveNoViolations()

    await userEvent.click(screen.getByRole('button', { name: 'Download my data' }))
    expect(await screen.findByText(/Your file is downloading/)).toBeVisible()
    expect(callTo(api, '/api/privacy/me/export').headers.get('X-CSRF-Token')).toBe(CSRF)
    expect(createObjectURL).toHaveBeenCalledOnce()
    expect(clickLink).toHaveBeenCalledOnce()
    expect(revokeObjectURL).not.toHaveBeenCalled() // later: the download may still be reading it
  })

  it('says what to do first when the account cannot be deleted yet', async () => {
    stubApi(signedIn(), {
      'GET /api/privacy/me/deletion': () => ({
        body: {
          can_delete: false,
          blockers: [
            {
              code: 'leads_team',
              message: 'You lead Lamplight. Make someone else the team leader first.',
              team_id: 'team-7',
            },
          ],
        },
      }),
    })
    const { container } = renderAt('/account')
    const notice = await screen.findByText('Before you can delete your account')
    const box = notice.closest('[data-slot="alert"]') as HTMLElement
    expect(within(box).getByText(/You lead Lamplight/)).toBeVisible()
    expect(within(box).getByRole('link', { name: 'Open the team page' })).toHaveAttribute(
      'href',
      '/teams/team-7',
    )
    expect(screen.queryByRole('button', { name: 'Delete my account' })).not.toBeInTheDocument()
    expect(await axePage(container)).toHaveNoViolations()
  })

  it('deletes the account with a code from the inbox, then says it is done', async () => {
    let deleted = false
    const api = stubApi(signedIn(), {
      'GET /api/privacy/me/deletion': canDelete,
      'GET /api/auth/session': () => ({ body: deleted ? signedOut : signedIn() }),
      'POST /api/privacy/me/deletion/code': () => ({
        status: 202,
        body: { status: 'check_email' },
      }),
      'POST /api/privacy/me/deletion': (init) => {
        const body = JSON.parse(typeof init?.body === 'string' ? init.body : '{}') as {
          code?: string
        }
        if (body.code !== '123456') {
          return { status: 422, body: { detail: { code: 'invalid_code', message: 'no' } } }
        }
        deleted = true
        return { body: { deleted: true } }
      },
    })
    const { router } = renderAt('/account')
    await userEvent.click(await screen.findByRole('button', { name: 'Delete my account' }))
    const dialog = await screen.findByRole('dialog', { name: 'Delete your account?' })
    expect(within(dialog).getByText(/pseudonymised/)).toBeVisible()
    expect(await axe(dialog)).toHaveNoViolations()

    await userEvent.click(within(dialog).getByRole('button', { name: 'Email me a code' }))
    const code = await within(dialog).findByRole('textbox', { name: '6-digit code' })
    expect(code).toHaveAttribute('autocomplete', 'one-time-code')
    expect(await axe(dialog)).toHaveNoViolations()
    expect(callTo(api, '/api/privacy/me/deletion/code').headers.get('X-CSRF-Token')).toBe(CSRF)

    await userEvent.type(code, '12')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Delete my account' }))
    expect(await within(dialog).findByText('Type the 6-digit code from the email.')).toBeVisible()
    expect(deletions(api)).toHaveLength(0)

    await userEvent.clear(code)
    await userEvent.type(code, '654321')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Delete my account' }))
    expect(await within(dialog).findByText(/That code didn.t work/)).toBeVisible()

    await userEvent.clear(code)
    await userEvent.type(code, '123 456')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Delete my account' }))
    expect(await screen.findByRole('heading', { name: 'Your account is deleted' })).toBeVisible()
    expect(router.state.location.pathname).toBe('/account-deleted')
    const last = deletions(api).at(-1)
    expect(last?.body).toEqual({ code: '123456' })
    expect(last?.headers.get('X-CSRF-Token')).toBe(CSRF)
  })

  it('shows the reason when the server refuses', async () => {
    stubApi(signedIn(), {
      'GET /api/privacy/me/deletion': canDelete,
      'POST /api/privacy/me/deletion/code': () => ({
        status: 202,
        body: { status: 'check_email' },
      }),
      'POST /api/privacy/me/deletion': () => ({
        status: 409,
        body: {
          detail: {
            code: 'deletion_blocked',
            message: 'You lead Lamplight. Make someone else the team leader first.',
          },
        },
      }),
    })
    renderAt('/account')
    await userEvent.click(await screen.findByRole('button', { name: 'Delete my account' }))
    const dialog = await screen.findByRole('dialog')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Email me a code' }))
    await userEvent.type(await within(dialog).findByRole('textbox'), '123456')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Delete my account' }))
    expect(await within(dialog).findByText(/You lead Lamplight/)).toBeVisible()
  })
})

describe('saving the file', () => {
  it('lets go of the file only after the download had time to read it', () => {
    vi.useFakeTimers()
    try {
      saveAsFile({ a: 1 })
      expect(clickLink).toHaveBeenCalledOnce()
      expect(revokeObjectURL).not.toHaveBeenCalled()
      vi.advanceTimersByTime(REVOKE_AFTER_MS)
      expect(revokeObjectURL).toHaveBeenCalledWith('blob:x')
    } finally {
      vi.useRealTimers()
    }
  })
})

describe('account deleted page', () => {
  it('needs no sign-in and leads back to the start', async () => {
    stubApi(signedOut)
    const { container } = renderAt('/account-deleted')
    expect(await screen.findByRole('heading', { name: 'Your account is deleted' })).toBeVisible()
    expect(screen.getByRole('link', { name: 'Back to the start' })).toHaveAttribute('href', '/')
    expect(await axePage(container)).toHaveNoViolations()
  })
})
