import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { Schemas } from '../../../api/client'
import type { SessionState } from '../../../app/auth/session'
import { callTo, CSRF, signedIn, stubApi, type Reply } from '../../../app/auth/testing'
import { axe } from '../../../test/axe'
import { panel } from './ai-provider-keys'

afterEach(() => {
  vi.unstubAllGlobals()
})

const admin = signedIn({ roles: ['admin', 'event-manager', 'participant'] })
const manager = signedIn({ roles: ['event-manager', 'participant'] })
// A made-up value for the form; generated, never a real key.
const SECRET = `sk-test-${Math.random().toString(36).slice(2)}-value`

function credential(overrides: Partial<Schemas['CredentialOut']> = {}): Schemas['CredentialOut'] {
  return {
    id: 'cred-1',
    name: 'anthropic-key-1',
    kind: 'anthropic_api_key',
    description: 'Pool key 1',
    version: 1,
    encryption_key_id: 'kek-0123456789abcdef',
    created_at: '2030-01-01T10:00:00Z',
    updated_at: '2030-01-01T10:00:00Z',
    rotated_at: null,
    ...overrides,
  }
}

function renderPanel(session: SessionState, routes: Record<string, () => Reply> = {}) {
  const mock = stubApi(session, routes)
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = render(
    <QueryClientProvider client={client}>
      <panel.Component />
    </QueryClientProvider>,
  )
  return { mock, ...view }
}

describe('AI provider keys panel', () => {
  it('is registered as a console panel', () => {
    expect(panel.id).toBe('ai-provider-keys')
    expect(panel.title).toBe('AI provider keys')
  })

  it('tells non-admins it is for admins, and never asks the API', async () => {
    const { mock } = renderPanel(manager)
    expect(await screen.findByText(/Only FaithTech admins/)).toBeInTheDocument()
    expect(callTo(mock, '/api/admin/credentials').count).toBe(0)
  })

  it('lists keys without any value, and is accessible', async () => {
    const { container } = renderPanel(admin, {
      'GET /api/admin/credentials': () => ({ body: [credential({ version: 3 })] }),
    })
    const list = await screen.findByRole('list', { name: 'Stored keys' })
    expect(within(list).getByText('anthropic-key-1')).toBeInTheDocument()
    expect(within(list).getByText(/Anthropic API key \(pool\) · version 3/)).toBeInTheDocument()
    expect(await axe(container)).toHaveNoViolations()
  })

  it('shows an empty state with the next step', async () => {
    renderPanel(admin, { 'GET /api/admin/credentials': () => ({ body: [] }) })
    expect(await screen.findByText('No keys yet')).toBeInTheDocument()
  })

  it('adds a key, sends the CSRF token, and clears the secret field', async () => {
    const user = userEvent.setup()
    let saved = false
    const { mock } = renderPanel(admin, {
      'GET /api/admin/credentials': () => ({ body: saved ? [credential()] : [] }),
      'POST /api/admin/credentials': () => {
        saved = true
        return { status: 201, body: credential() }
      },
    })
    await screen.findByText('No keys yet')
    await user.type(screen.getByLabelText(/^Name/), 'anthropic-key-1')
    const secret = screen.getByLabelText(/^Secret value/)
    expect(secret).toHaveAttribute('type', 'password')
    expect(secret).toHaveAttribute('autocomplete', 'new-password')
    await user.type(secret, SECRET)
    await user.click(screen.getByRole('button', { name: 'Save key' }))

    expect(await screen.findByText(/Saved anthropic-key-1/)).toBeInTheDocument()
    const sent = callTo(mock, '/api/admin/credentials', 1)
    expect(sent.body).toEqual({
      name: 'anthropic-key-1',
      kind: 'anthropic_api_key',
      description: '',
      value: SECRET,
    })
    expect(sent.headers.get('X-CSRF-Token')).toBe(CSRF)
    expect(screen.getByLabelText(/^Secret value/)).toHaveValue('')
    expect(document.body.textContent).not.toContain(SECRET)
    expect(await screen.findByRole('list', { name: 'Stored keys' })).toBeInTheDocument()
  })

  it('shows the API field messages next to the fields', async () => {
    const user = userEvent.setup()
    renderPanel(admin, {
      'GET /api/admin/credentials': () => ({ body: [] }),
      'POST /api/admin/credentials': () => ({
        status: 422,
        body: {
          detail: {
            code: 'invalid_credential',
            message: 'The secret looks too short.',
            fields: { value: 'The secret looks too short.' },
          },
        },
      }),
    })
    await screen.findByText('No keys yet')
    await user.type(screen.getByLabelText(/^Name/), 'k1')
    await user.type(screen.getByLabelText(/^Secret value/), 'abc')
    await user.click(screen.getByRole('button', { name: 'Save key' }))
    await waitFor(() => {
      expect(screen.getByLabelText(/^Secret value/)).toHaveAccessibleDescription(/too short/)
    })
  })

  it('replaces a value', async () => {
    const user = userEvent.setup()
    const { mock } = renderPanel(admin, {
      'GET /api/admin/credentials': () => ({ body: [credential()] }),
      'POST /api/admin/credentials/cred-1/rotate': () => ({ body: credential({ version: 2 }) }),
    })
    await user.click(await screen.findByRole('button', { name: 'Replace value' }))
    await user.type(screen.getByLabelText(/^New value for anthropic-key-1/), SECRET)
    await user.click(screen.getByRole('button', { name: 'Save new value' }))
    await waitFor(() => {
      expect(callTo(mock, '/api/admin/credentials/cred-1/rotate').body).toEqual({ value: SECRET })
    })
    await waitFor(() => {
      expect(screen.queryByLabelText(/^New value/)).not.toBeInTheDocument()
    })
  })

  it('explains a missing master key', async () => {
    renderPanel(admin, {
      'GET /api/admin/credentials': () => ({
        status: 503,
        body: { detail: { code: 'credential_store_unavailable', message: 'x' } },
      }),
    })
    expect(await screen.findByRole('alert')).toHaveTextContent(/master key is missing/)
  })
})
