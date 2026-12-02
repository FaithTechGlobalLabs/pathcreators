import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { callTo, CSRF, signedIn, stubApi, type Reply } from '../../app/auth/testing'
import { axe } from '../../test/axe'
import { AiGatewayPage } from './AiGatewayPage'
import type { Capacity, Change, Credential, Price, Upstream } from './api'
import { healthLabel, usd } from './api'
import { nav } from './nav'
import { routes } from './routes'

afterEach(() => {
  vi.unstubAllGlobals()
})

const admin = signedIn({ roles: ['admin', 'event-manager', 'participant'] })
const SECRET = 'sk-test-' + 'x'.repeat(24) // a made-up value; never a real key

function upstream(overrides: Partial<Upstream> = {}): Upstream {
  return {
    id: 'u-1',
    name: 'anthropic-1',
    type: 'anthropic_api',
    provider: 'anthropic',
    base_url: 'https://api.anthropic.com',
    credential: 'pool-1',
    enabled: true,
    tier: 1,
    models: [],
    model_map: {},
    capabilities: {},
    level: 'claude_code',
    limits: { requests_per_minute: 50, custom_limit: 7 },
    settings: {},
    health: { state: 'closed', failures: 0, last_error: '', served: 4 },
    capability: null,
    ...overrides,
  }
}

function credential(overrides: Partial<Credential> = {}): Credential {
  return {
    id: 'c-1',
    name: 'pool-1',
    kind: 'anthropic_api_key',
    description: '',
    version: 3,
    encryption_key_id: 'kek-1',
    created_at: '2030-01-01T10:00:00Z',
    updated_at: '2030-01-01T10:00:00Z',
    rotated_at: '2030-01-02T10:00:00Z',
    retired_at: null,
    ...overrides,
  }
}

function price(overrides: Partial<Price> = {}): Price {
  return {
    id: 'p-1',
    model: 'claude-sonnet-4-5*',
    upstream: '*',
    effective_from: '2026-01-01T00:00:00Z',
    input_usd_per_mtok: '3.000000',
    output_usd_per_mtok: '15.000000',
    cache_write_usd_per_mtok: '3.750000',
    cache_read_usd_per_mtok: '0.300000',
    note: null,
    status: 'in_effect',
    withdrawal_closes_at: null,
    created_at: '2026-01-01T00:00:00Z',
    ...overrides,
  }
}

const figures = {
  ai_tokens_per_hour: null,
  ai_requests_per_hour: 3000,
  ai_concurrent_builders: 300,
  design_requests_per_hour: 500,
  source: 'upstream pool',
}

const capacity: Capacity = {
  upstreams: [
    {
      name: 'anthropic-1',
      type: 'anthropic_api',
      enabled: true,
      tier: 1,
      requests_per_minute: 50,
      tokens_per_minute: null,
      concurrency: null,
      weight: null,
      health: 'closed',
    },
  ],
  pool: figures,
  configured: { ...figures, ai_requests_per_hour: null, source: 'settings' },
  from_upstreams: ['ai_requests_per_hour'],
  peak_factor: 2,
}

const changes: { entries: Change[] } = {
  entries: [
    {
      seq: 9,
      at: '2030-01-02T10:00:00Z',
      actor: { type: 'user', user_id: 'u-9', name: 'Amal Admin' },
      action: 'credential.rotated',
      target_type: 'credential',
      target_id: 'c-1',
      event_id: null,
      team_id: null,
      details: { name: 'pool-1', version: 3 },
    },
    {
      seq: 8,
      at: '2030-01-02T09:00:00Z',
      actor: { type: 'user', user_id: 'u-9', name: 'Amal Admin' },
      action: 'upstream.updated',
      target_type: 'upstream',
      target_id: 'up-1',
      event_id: null,
      team_id: null,
      details: { name: 'anthropic-1', changed: ['enabled'], enabled: false },
    },
    {
      seq: 7,
      at: '2030-01-02T08:00:00Z',
      actor: { type: 'user', user_id: 'u-9', name: 'Amal Admin' },
      action: 'upstream.updated',
      target_type: 'upstream',
      target_id: 'up-1',
      event_id: null,
      team_id: null,
      details: { name: 'anthropic-1', changed: ['base_url', 'tier'] },
    },
  ],
}

function renderPage(routesOverride: Record<string, () => Reply> = {}, path = '/admin/ai-gateway') {
  const mock = stubApi(admin, {
    'GET /api/admin/routing/upstreams': () => ({ body: [upstream()] }),
    'GET /api/admin/credentials': () => ({ body: [credential()] }),
    'GET /api/admin/ai-gateway/prices': () => ({
      body: [
        price(),
        price({ id: 'p-0', status: 'replaced', input_usd_per_mtok: '4.000000' }),
        price({
          id: 'p-2',
          status: 'scheduled',
          effective_from: '2099-01-01T00:00:00Z',
          withdrawal_closes_at: '2098-12-31T23:58:00Z',
        }),
        price({
          id: 'p-3',
          model: 'claude-opus-5-5*',
          status: 'scheduled',
          effective_from: '2026-01-01T00:01:00Z',
          withdrawal_closes_at: '2025-12-31T23:59:00Z', // too close to its start: no withdraw
        }),
      ],
    }),
    'GET /api/admin/ai-gateway/capacity': () => ({ body: capacity }),
    'GET /api/admin/ai-gateway/changes': () => ({ body: changes }),
    ...routesOverride,
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <main>
          <AiGatewayPage />
        </main>
      </MemoryRouter>
    </QueryClientProvider>,
  )
  return { mock, ...view }
}

/** A row's "⋯" menu, then one of its actions. */
async function rowAction(user: ReturnType<typeof userEvent.setup>, row: string, action: string) {
  await user.click(await screen.findByRole('button', { name: `Actions for ${row}` }))
  await user.click(await screen.findByRole('menuitem', { name: action }))
}

async function openTab(name: string) {
  const user = userEvent.setup()
  await user.click(screen.getByRole('tab', { name }))
  return user
}

describe('AI gateway settings page', () => {
  it('is an admin-only page with a nav item', () => {
    expect(nav).toMatchObject({ to: '/admin/ai-gateway', roles: ['admin'] })
    expect(routes[0]).toMatchObject({
      path: 'admin/ai-gateway',
      handle: { auth: { roles: ['admin'] } },
    })
  })

  it('shows the upstream pool with health and key version, and is accessible', async () => {
    const { container } = renderPage()
    const table = await screen.findByRole('table', { name: 'Upstreams' })
    const row = within(table).getByRole('row', { name: /anthropic-1/ })
    expect(within(row).getByText('Healthy')).toBeInTheDocument()
    expect(await within(row).findByText(/\(version 3\)/)).toBeInTheDocument()
    // Remove and the rest are in the row's "⋯" menu, not a row of buttons (C-09).
    expect(within(row).queryByRole('button', { name: /Remove/ })).toBeNull()
    expect(await axe(container)).toHaveNoViolations()
  })

  it('keeps the open tab in the address', async () => {
    renderPage({}, '/admin/ai-gateway?tab=prices')
    expect(await screen.findByRole('tab', { name: 'Prices' })).toHaveAttribute(
      'aria-selected',
      'true',
    )
    expect(await screen.findByRole('table', { name: 'Model prices' })).toBeInTheDocument()
  })

  it('removes an upstream only after its name is typed, saying what it changes', async () => {
    const user = userEvent.setup()
    const { mock } = renderPage({
      'DELETE /api/admin/routing/upstreams/anthropic-1': () => ({ status: 204, body: null }),
    })
    await rowAction(user, 'anthropic-1', 'Remove…')
    const dialog = await screen.findByRole('dialog', { name: 'Remove anthropic-1?' })
    expect(within(dialog).getByText(/move to the other upstreams/)).toBeVisible()
    const remove = within(dialog).getByRole('button', { name: 'Remove' })
    expect(remove).toBeDisabled()
    await user.type(within(dialog).getByRole('textbox', { name: /to confirm/ }), 'anthropic-1')
    await user.click(remove)
    await vi.waitFor(() => {
      expect(callTo(mock, '/api/admin/routing/upstreams/anthropic-1').count).toBe(1)
    })
  })

  it('says what to do when there are no upstreams', async () => {
    renderPage({ 'GET /api/admin/routing/upstreams': () => ({ body: [] }) })
    expect(await screen.findByRole('heading', { name: 'No upstreams yet' })).toBeVisible()
  })

  it('asks before disabling an upstream', async () => {
    const user = userEvent.setup()
    const { mock } = renderPage({
      'PATCH /api/admin/routing/upstreams/anthropic-1': () => ({
        body: upstream({ enabled: false }),
      }),
    })
    await rowAction(user, 'anthropic-1', 'Disable…')
    const dialog = await screen.findByRole('dialog', { name: 'Disable anthropic-1?' })
    expect(callTo(mock, '/api/admin/routing/upstreams/anthropic-1').count).toBe(0)
    expect(await axe(dialog)).toHaveNoViolations()
    await user.click(within(dialog).getByRole('button', { name: 'Disable' }))
    const sent = callTo(mock, '/api/admin/routing/upstreams/anthropic-1')
    expect(sent.body).toEqual({ enabled: false })
    expect(sent.headers.get('X-CSRF-Token')).toBe(CSRF)
  })

  it('edits an upstream after confirming', async () => {
    const user = userEvent.setup()
    const { mock } = renderPage({
      'PATCH /api/admin/routing/upstreams/anthropic-1': () => ({ body: upstream({ tier: 2 }) }),
    })
    await rowAction(user, 'anthropic-1', 'Edit…')
    const dialog = await screen.findByRole('dialog')
    const tier = within(dialog).getByLabelText(/^Tier/)
    await user.clear(tier)
    await user.type(tier, '2')
    await user.click(within(dialog).getByRole('button', { name: 'Save changes' }))
    expect(callTo(mock, '/api/admin/routing/upstreams/anthropic-1').body).toEqual({
      base_url: 'https://api.anthropic.com',
      credential: 'pool-1',
      tier: 2,
      models: [],
    })
  })

  it('rotates a key write-only, with the steps shown first', async () => {
    const user = userEvent.setup()
    const { mock } = renderPage({
      'POST /api/admin/credentials/c-1/rotate': () => ({ body: credential({ version: 4 }) }),
    })
    await rowAction(user, 'anthropic-1', 'Rotate key…')
    const dialog = await screen.findByRole('dialog', { name: 'Rotate pool-1' })
    expect(within(dialog).getByText(/Create a new key at the provider/)).toBeInTheDocument()
    expect(within(dialog).getByText(/Used by anthropic-1/)).toBeInTheDocument()
    const confirm = within(dialog).getByRole('button', { name: 'Rotate now' })
    expect(confirm).toBeDisabled()
    const field = within(dialog).getByLabelText(/^New key/)
    expect(field).toHaveAttribute('type', 'password')
    await user.type(field, SECRET)
    await user.click(confirm)
    expect(callTo(mock, '/api/admin/credentials/c-1/rotate').body).toEqual({ value: SECRET })
    expect(await screen.findByRole('table', { name: 'Upstreams' })).toBeInTheDocument()
    expect(screen.queryByDisplayValue(SECRET)).toBeNull()
    expect(document.body.textContent).not.toContain(SECRET)
  })

  it('adds a cloud upstream by key name after confirming', async () => {
    const user = userEvent.setup()
    const { mock } = renderPage({
      'GET /api/admin/credentials': () => ({
        body: [credential({ id: 'c-2', name: 'aws-bedrock', kind: 'cloud_credential' })],
      }),
      'POST /api/admin/routing/upstreams': () => ({
        status: 201,
        body: upstream({ name: 'bedrock-1', type: 'cloud_claude' }),
      }),
    })
    await screen.findByRole('table', { name: 'Upstreams' })
    // The form is in a side sheet until it is wanted (C-11).
    expect(screen.queryByRole('form', { name: 'Add an upstream' })).toBeNull()
    await user.click(screen.getByRole('button', { name: 'Add upstream' }))
    const form = await screen.findByRole('form', { name: 'Add an upstream' })
    await user.type(within(form).getByLabelText(/^Name/), 'bedrock-1')
    await user.selectOptions(within(form).getByLabelText(/^Kind/), 'cloud_claude')
    await user.type(within(form).getByLabelText(/^Region/), 'us-east-1')
    // The hint says what the API accepts (#42).
    expect(within(form).getByText(/http:\/\/ is only for a local test server/)).toBeVisible()
    await user.type(
      within(form).getByLabelText(/^Address/),
      'https://bedrock-runtime.us-east-1.amazonaws.com',
    )
    await user.selectOptions(within(form).getByLabelText(/^Key/), 'aws-bedrock')
    await user.type(
      within(form).getByLabelText(/^Model it serves/),
      'us.anthropic.claude-sonnet-4-5-20250929-v1:0',
    )
    await user.click(within(form).getByRole('button', { name: 'Add upstream' }))
    const dialog = await screen.findByRole('dialog', { name: 'Add bedrock-1?' })
    await user.click(within(dialog).getByRole('button', { name: 'Add upstream' }))
    expect(await screen.findByText(/Added bedrock-1/)).toBeInTheDocument()
    expect(callTo(mock, '/api/admin/routing/upstreams', 1).body).toEqual({
      name: 'bedrock-1',
      type: 'cloud_claude',
      base_url: 'https://bedrock-runtime.us-east-1.amazonaws.com',
      credential: 'aws-bedrock',
      tier: 1,
      model_map: { '*': 'us.anthropic.claude-sonnet-4-5-20250929-v1:0' },
      settings: { provider: 'bedrock', region: 'us-east-1' },
    })
  })

  it('adds a key write-only and lists who uses each key', async () => {
    const { mock } = renderPage({
      'POST /api/admin/credentials': () => ({
        status: 201,
        body: credential({ id: 'c-3', name: 'pool-2', version: 1 }),
      }),
    })
    const user = await openTab('Keys')
    expect(await screen.findByText('Used by anthropic-1')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Add key' }))
    const form = await screen.findByRole('form', { name: 'Add a key' })
    await user.type(within(form).getByLabelText(/^Name/), 'pool-2')
    await user.type(within(form).getByLabelText(/^Secret value/), SECRET)
    await user.click(within(form).getByRole('button', { name: 'Save key' }))
    const dialog = await screen.findByRole('dialog', { name: 'Save pool-2?' })
    await user.click(within(dialog).getByRole('button', { name: 'Save key' }))
    expect(await screen.findByText(/Saved pool-2/)).toBeInTheDocument()
    const posted = mock.mock.calls.find(([, init]) => init?.method === 'POST')?.[1]?.body
    expect(typeof posted === 'string' ? JSON.parse(posted) : null).toMatchObject({
      name: 'pool-2',
      value: SECRET,
    })
    expect(screen.queryByDisplayValue(SECRET)).toBeNull()
  })

  it('retires a key no enabled upstream uses, and restores a retired one', async () => {
    const { mock } = renderPage({
      'GET /api/admin/credentials': () => ({
        body: [
          credential(),
          credential({ id: 'c-4', name: 'spare' }),
          credential({ id: 'c-5', name: 'old', retired_at: '2030-01-03T10:00:00Z' }),
        ],
      }),
      'POST /api/admin/credentials/c-4/retire': () => ({ body: credential({ id: 'c-4' }) }),
      'POST /api/admin/credentials/c-5/restore': () => ({ body: credential({ id: 'c-5' }) }),
    })
    const user = await openTab('Keys')
    await rowAction(user, 'pool-1', 'Retire…')
    let dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText(/used by anthropic-1/)).toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: 'Retire' })).toBeDisabled()
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }))

    await rowAction(user, 'spare', 'Retire…')
    dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Retire' }))
    expect(callTo(mock, '/api/admin/credentials/c-4/retire').count).toBe(1)

    expect(screen.getByText('Retired')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Actions for old' }))
    expect(screen.queryByRole('menuitem', { name: 'Rotate key…' })).toBeNull()
    await user.click(await screen.findByRole('menuitem', { name: 'Restore…' }))
    dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Restore' }))
    expect(callTo(mock, '/api/admin/credentials/c-5/restore').count).toBe(1)
  })

  it('shows prices with their status, hides history until asked, and is accessible', async () => {
    const { container } = renderPage()
    const user = await openTab('Prices')
    const table = await screen.findByRole('table', { name: 'Model prices' })
    expect(within(table).getByText('In effect')).toBeInTheDocument()
    expect(within(table).getAllByText('Scheduled')).toHaveLength(2)
    // Only a price far enough from its start can be withdrawn.
    expect(
      within(table).getAllByRole('button', { name: /^Withdraw the scheduled price/ }),
    ).toHaveLength(1)
    expect(within(table).queryByText('Replaced')).toBeNull()
    await user.click(screen.getByLabelText(/Show replaced and withdrawn prices/))
    expect(within(table).getByText('Replaced')).toBeInTheDocument()
    expect(await axe(container)).toHaveNoViolations()
  })

  it('adds a price after confirming and shows the API checks next to the field', async () => {
    let attempt = 0
    const { mock } = renderPage({
      'POST /api/admin/ai-gateway/prices': () => {
        attempt += 1
        if (attempt === 1) {
          return {
            status: 422,
            body: {
              detail: {
                code: 'invalid_price',
                message: 'That is more than $1000 per million tokens.',
                fields: { output_usd_per_mtok: 'That is more than $1000 per million tokens.' },
              },
            },
          }
        }
        return { status: 201, body: price({ id: 'p-9', model: 'claude-haiku-5-5*' }) }
      },
    })
    const user = await openTab('Prices')
    await user.click(screen.getByRole('button', { name: 'Add price' }))
    const form = await screen.findByRole('form', { name: 'Add a price' })
    await user.click(within(form).getByRole('button', { name: 'Add price' }))
    expect(within(form).getByText(/Enter the model id/)).toBeInTheDocument() // checked here first
    await user.type(within(form).getByLabelText(/^Model/), 'claude-haiku-5-5*')
    await user.type(within(form).getByLabelText(/^Input/), '0.1')
    await user.type(within(form).getByLabelText(/^Output/), '5000')
    await user.click(within(form).getByRole('button', { name: 'Add price' }))
    let dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Add price' }))
    // The dialog stays open with the message; the field is marked behind it.
    expect(await within(dialog).findByRole('alert')).toHaveTextContent(/more than \$1000/)
    expect(within(form).getByText(/more than \$1000/)).toBeInTheDocument()
    const output = within(form).getByLabelText(/^Output/)
    expect(output).toHaveAttribute('aria-invalid', 'true')
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    await user.clear(output)
    await user.type(output, '0.5')
    await user.click(within(form).getByRole('button', { name: 'Add price' }))
    dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText(/from now/)).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'Add price' }))
    expect(await screen.findByText(/Saved the price for claude-haiku-5-5\*/)).toBeInTheDocument()
    expect(callTo(mock, '/api/admin/ai-gateway/prices', 2).body).toEqual({
      model: 'claude-haiku-5-5*',
      upstream: '*',
      input_usd_per_mtok: '0.1',
      output_usd_per_mtok: '0.5',
      cache_write_usd_per_mtok: null,
      cache_read_usd_per_mtok: null,
      effective_from: null,
      note: null,
    })
  })

  it('withdraws a scheduled price after confirming', async () => {
    const { mock } = renderPage({
      'DELETE /api/admin/ai-gateway/prices/p-2': () => ({ body: price({ id: 'p-2' }) }),
    })
    const user = await openTab('Prices')
    await user.click(
      await screen.findByRole('button', {
        name: 'Withdraw the scheduled price for claude-sonnet-4-5*',
      }),
    )
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Withdraw' }))
    expect(callTo(mock, '/api/admin/ai-gateway/prices/p-2').count).toBe(1)
  })

  it('shows capacity from upstream limits and edits limits, keeping unknown ones', async () => {
    const { mock } = renderPage({
      'PATCH /api/admin/routing/upstreams/anthropic-1': () => ({ body: upstream() }),
    })
    const user = await openTab('Capacity')
    const totals = await screen.findByRole('table', { name: 'Capacity events are checked against' })
    const row = within(totals).getByText('AI requests per hour').closest('tr') as HTMLElement
    expect(within(row).getByText('3,000')).toBeInTheDocument()
    expect(within(row).getByText('Upstream limits')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Edit limits of anthropic-1' }))
    const dialog = await screen.findByRole('dialog')
    const tpm = within(dialog).getByLabelText('Tokens per minute')
    await user.type(tpm, 'lots')
    expect(within(dialog).getByRole('button', { name: 'Save limits' })).toBeDisabled()
    await user.clear(tpm)
    await user.type(tpm, '40000')
    await user.click(within(dialog).getByRole('button', { name: 'Save limits' }))
    await vi.waitFor(() => {
      expect(callTo(mock, '/api/admin/routing/upstreams/anthropic-1').body).toEqual({
        limits: { custom_limit: 7, requests_per_minute: 50, tokens_per_minute: 40000 },
      })
    })
  })

  it('lists who changed what', async () => {
    renderPage()
    await openTab('Change log')
    const table = await screen.findByRole('table', { name: 'Latest changes' })
    expect(within(table).getAllByText('Amal Admin')).toHaveLength(3)
    expect(within(table).getByText(/Rotated key/)).toBeInTheDocument()
    expect(within(table).getByText('pool-1 (now version 3)')).toBeInTheDocument()
    // Switching one off says so, and changes name their fields in words (#43).
    expect(within(table).getByText(/Disabled upstream/)).toBeInTheDocument()
    expect(within(table).getByText('anthropic-1 (address, tier)')).toBeInTheDocument()
    // Times name their zone, never raw ISO (#44).
    expect(within(table).queryByText(/2030-01-02T/)).toBeNull()
    expect(within(table).getAllByText(/2 Jan 2030, \d\d:\d\d \(/)).toHaveLength(3)
  })
})

describe('helpers', () => {
  it('a new upstream, with no health yet, is not checked yet rather than healthy (#41)', () => {
    expect(healthLabel({ enabled: true, state: null }).text).toBe('Not checked yet')
    expect(healthLabel({ enabled: true, state: 'closed' }).text).toBe('Healthy')
  })

  it('formats prices per million tokens', () => {
    expect(usd('3.000000')).toBe('$3.00')
    expect(usd('0.300000')).toBe('$0.30')
    expect(usd('0.125000')).toBe('$0.125')
  })
})
