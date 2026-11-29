import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { SessionState } from '../../../app/auth/session'
import { callTo, CSRF, signedIn, stubApi, type Reply } from '../../../app/auth/testing'
import { axe } from '../../../test/axe'
import type { EventItem } from '../../events/api'
import { ConsoleEventContext, type ConsoleEventState } from '../layout/console-event'
import type { Policy, RoutingUsage, Upstream } from './_ai-routing-api'
import { describeAttempt, tiersFrom } from './_ai-routing-api'
import { panel } from './ai-routing'

afterEach(() => {
  vi.unstubAllGlobals()
})

const EVENT = 'evt-1'
const admin = signedIn({ roles: ['admin', 'event-manager', 'participant'] })
const manager = signedIn({ roles: ['event-manager', 'participant'] })

const event = { id: EVENT, name: 'Build Night Amman', status: 'open' } as unknown as EventItem
const consoleEvent: ConsoleEventState = {
  status: 'ready',
  event,
  events: [event],
  choose: () => undefined,
  retry: () => undefined,
}

function upstream(overrides: Partial<Upstream> = {}): Upstream {
  return {
    id: 'u-1',
    name: 'anthropic-1',
    type: 'anthropic_api',
    provider: 'anthropic',
    base_url: 'https://api.anthropic.com',
    credential: 'anthropic-pool-1',
    enabled: true,
    tier: 1,
    models: [],
    model_map: {},
    capabilities: {},
    level: 'claude_code',
    limits: {},
    settings: {},
    health: { state: 'closed', failures: 0, last_error: '', served: 4 },
    capability: null,
    ...overrides,
  }
}

const policy: Policy = {
  event_id: EVENT,
  custom: false,
  tiers: [],
  allowed_models: ['claude-*'],
  default_model: null,
  allowed_types: ['anthropic_api', 'cloud_claude'],
  effective: [
    { upstream: 'anthropic-1', type: 'anthropic_api', tier: 1, serves: true, reason: '' },
    { upstream: 'bedrock-1', type: 'cloud_claude', tier: 2, serves: true, reason: '' },
    {
      upstream: 'oss-1',
      type: 'other_provider',
      tier: null,
      serves: false,
      reason: 'other_provider upstreams are not allowed for this event',
    },
  ],
}

const usage: RoutingUsage = {
  event_id: EVENT,
  by_upstream: [
    {
      upstream: 'bedrock-1',
      served_model: 'us.anthropic.claude-sonnet-4-5-20250929-v1:0',
      requests: 1,
      input_tokens: 100,
      output_tokens: 20,
      cache_read_tokens: 0,
      cache_write_tokens: 0,
      cost_usd: 0.0006,
    },
  ],
  recent: [
    {
      occurred_at: '2030-01-01T10:00:02Z',
      team_id: 't-1',
      team_name: 'Cedar',
      route: '/v1/messages',
      requested_model: 'claude-sonnet-4-5',
      served_model: 'us.anthropic.claude-sonnet-4-5-20250929-v1:0',
      upstream: 'bedrock-1',
      attempts: ['anthropic-1:5xx', 'bedrock-1:ok'],
      outcome: 'ok',
      status: 200,
      input_tokens: 100,
      output_tokens: 20,
      cost_usd: 0.0006,
      duration_ms: 900,
    },
  ],
}

function renderPanel(session: SessionState, routes: Record<string, () => Reply> = {}) {
  const mock = stubApi(session, {
    [`GET /api/admin/routing/events/${EVENT}/usage`]: () => ({ body: usage }),
    [`GET /api/admin/routing/events/${EVENT}/policy`]: () => ({ body: policy }),
    'GET /api/admin/routing/upstreams': () => ({ body: [upstream()] }),
    'GET /api/admin/credentials': () => ({ body: [] }),
    ...routes,
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = render(
    <QueryClientProvider client={client}>
      <ConsoleEventContext.Provider value={consoleEvent}>
        <panel.Component />
      </ConsoleEventContext.Provider>
    </QueryClientProvider>,
  )
  return { mock, ...view }
}

describe('AI upstreams and routing panel', () => {
  it('is registered as a console panel', () => {
    expect(panel.id).toBe('ai-routing')
    expect(panel.title).toBe('AI upstreams and routing')
  })

  it('shows managers which upstream served each request, read-only, and is accessible', async () => {
    const { mock, container } = renderPanel(manager)
    const latest = await screen.findByRole('table', { name: 'Latest requests' })
    const row = within(latest).getByText('Cedar').closest('tr')
    expect(row).not.toBeNull()
    expect(within(row as HTMLElement).getByText('bedrock-1')).toBeInTheDocument()
    expect(
      within(row as HTMLElement).getByText('after: anthropic-1 failed (5xx)'),
    ).toBeInTheDocument()
    expect(await screen.findByText(/uses the default/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Save routing' })).toBeNull()
    expect(screen.getByText(/No: other_provider upstreams are not allowed/)).toBeInTheDocument()
    expect(callTo(mock, '/api/admin/routing/upstreams').count).toBe(0)
    expect(await axe(container)).toHaveNoViolations()
  })

  it('lets admins set the primary and fallback tiers', async () => {
    const user = userEvent.setup()
    const { mock } = renderPanel(admin, {
      [`PUT /api/admin/routing/events/${EVENT}/policy`]: () => ({
        body: { ...policy, custom: true, tiers: [['anthropic-1'], ['bedrock-1']] },
      }),
    })
    await user.selectOptions(await screen.findByLabelText('Role of anthropic-1'), 'Primary')
    await user.selectOptions(screen.getByLabelText('Role of bedrock-1'), 'Fallback 1')
    await user.click(screen.getByRole('button', { name: 'Save routing' }))
    expect(await screen.findByText(/Saved. The gateway uses it/)).toBeInTheDocument()
    const sent = callTo(mock, `/api/admin/routing/events/${EVENT}/policy`, 1)
    expect(sent.body).toEqual({
      tiers: [['anthropic-1'], ['bedrock-1']],
      allowed_types: ['anthropic_api', 'cloud_claude'],
      allowed_models: ['claude-*'],
    })
    expect(sent.headers.get('X-CSRF-Token')).toBe(CSRF)
  })

  it('explains when an other provider has not passed its capability test', async () => {
    const user = userEvent.setup()
    const message =
      'oss-1 can’t serve this event yet: an other provider needs a passing capability test first.'
    renderPanel(admin, {
      [`PUT /api/admin/routing/events/${EVENT}/policy`]: () => ({
        status: 409,
        body: { detail: { code: 'capability_test_required', message } },
      }),
    })
    await user.selectOptions(await screen.findByLabelText('Role of oss-1'), 'Fallback 2')
    await user.click(screen.getByRole('button', { name: 'Save routing' }))
    expect(await screen.findByText(message)).toBeInTheDocument()
  })

  it('adds a cloud upstream by credential name, never a value, and switches upstreams off', async () => {
    const user = userEvent.setup()
    const { mock } = renderPanel(admin, {
      'GET /api/admin/credentials': () => ({
        body: [
          {
            id: 'c-1',
            name: 'aws-bedrock',
            kind: 'cloud_credential',
            description: '',
            version: 1,
            encryption_key_id: 'kek',
            created_at: '2030-01-01T10:00:00Z',
            updated_at: '2030-01-01T10:00:00Z',
            rotated_at: null,
          },
        ],
      }),
      'POST /api/admin/routing/upstreams': () => ({
        status: 201,
        body: upstream({ name: 'bedrock-1', type: 'cloud_claude' }),
      }),
      'PATCH /api/admin/routing/upstreams/anthropic-1': () => ({
        body: upstream({ enabled: false }),
      }),
    })
    const list = await screen.findByRole('list', { name: 'Upstreams' })
    expect(within(list).getByText('Healthy')).toBeInTheDocument()
    await user.click(within(list).getByRole('button', { name: 'Disable' }))
    expect(callTo(mock, '/api/admin/routing/upstreams/anthropic-1').body).toEqual({
      enabled: false,
    })

    await user.type(screen.getByLabelText(/^Name/), 'bedrock-1')
    await user.selectOptions(screen.getByLabelText(/^Kind/), 'cloud_claude')
    await user.type(screen.getByLabelText(/^Region/), 'us-east-1')
    await user.type(
      screen.getByLabelText(/^Address/),
      'https://bedrock-runtime.us-east-1.amazonaws.com',
    )
    await user.selectOptions(screen.getByLabelText(/^Key/), 'aws-bedrock')
    await user.type(
      screen.getByLabelText(/^Model it serves/),
      'us.anthropic.claude-sonnet-4-5-20250929-v1:0',
    )
    await user.click(screen.getByRole('button', { name: 'Add upstream' }))
    expect(await screen.findByText(/Added bedrock-1/)).toBeInTheDocument()
    const post = mock.mock.calls.find(
      ([input, init]) =>
        typeof input === 'string' &&
        input.endsWith('/api/admin/routing/upstreams') &&
        init?.method === 'POST',
    )
    const body = post?.[1]?.body
    expect(typeof body === 'string' ? JSON.parse(body) : null).toEqual({
      name: 'bedrock-1',
      type: 'cloud_claude',
      base_url: 'https://bedrock-runtime.us-east-1.amazonaws.com',
      credential: 'aws-bedrock',
      tier: 1,
      model_map: { '*': 'us.anthropic.claude-sonnet-4-5-20250929-v1:0' },
      settings: { provider: 'bedrock', region: 'us-east-1' },
    })
  })
})

describe('routing helpers', () => {
  it('turns tier choices into tiers, primary first', () => {
    expect(tiersFrom({ b: 2, a: 1, c: 0, d: 2 })).toEqual([['a'], ['b', 'd']])
    expect(tiersFrom({ x: 3 })).toEqual([['x']])
  })

  it('describes attempts in plain words', () => {
    expect(describeAttempt('key-a:local_pool_full')).toBe('key-a failed (local pool full)')
    expect(describeAttempt('key-b:ok')).toBe('key-b')
  })
})
