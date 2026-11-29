import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { Schemas } from '../../../api/client'
import { callTo, CSRF, problem, signedIn, stubApi, type Reply } from '../../../app/auth/testing'
import { axe } from '../../../test/axe'
import { Console } from '../Console'
import { consolePanels } from '../registry'
import { panel } from './alerts'

afterEach(() => {
  vi.unstubAllGlobals()
})

const EVENT_ID = '11111111-1111-4111-8111-111111111111'
const TEAM_ID = '22222222-2222-4222-8222-222222222222'
const TOKEN_ID = '33333333-3333-4333-8333-333333333333'
const DANIEL_ID = '44444444-4444-4444-8444-444444444444'
const ALERTS_URL = `/api/alerts/events/${EVENT_ID}`
const SECRET_HOOK = 'https://hooks.slack.com/services/T0/B0/not-a-real-hook'

type EventAlerts = Schemas['EventAlertsOut']

function quotaAlert(overrides: Partial<Schemas['AlertOut']> = {}): Schemas['AlertOut'] {
  return {
    id: 'a-quota',
    kind: 'quota_80',
    subject: `${TEAM_ID}:ai`,
    team_id: TEAM_ID,
    team_name: 'Lamplight',
    headline: 'Lamplight has used 80% of its AI budget',
    detail: 'When it runs out, AI pauses for the whole team.',
    next_step: 'Check in with the team, or raise its quota if it needs more.',
    active: true,
    fired_at: '2030-03-10T18:05:00Z',
    cleared_at: null,
    fire_count: 1,
    platform: false,
    sent: true,
    suppressed_reason: null,
    ...overrides,
  }
}

function tokenFlag(overrides: Partial<Schemas['TokenFlagOut']> = {}): Schemas['TokenFlagOut'] {
  return {
    alert_id: 'a-token',
    kind: 'token_many_networks',
    active: true,
    fired_at: '2030-03-10T18:10:00Z',
    token_id: TOKEN_ID,
    team_id: TEAM_ID,
    team_name: 'Lamplight',
    builder_user_id: DANIEL_ID,
    builder_name: 'Daniel Saad',
    device_name: 'daniels-laptop',
    networks: 3,
    requests: 12,
    signed_out: false,
    builder_paused: false,
    ...overrides,
  }
}

function makeAlerts(overrides: Partial<EventAlerts> = {}): EventAlerts {
  return {
    event_id: EVENT_ID,
    generated_at: '2030-03-10T18:11:00Z',
    webhook: { configured: false, set_at: null },
    alerts: [],
    token_flags: [],
    ...overrides,
  }
}

function renderPanel(routes: Record<string, (init?: RequestInit, url?: string) => Reply>) {
  const mock = stubApi(signedIn({ roles: ['event-manager'] }), {
    'GET /api/events': () => ({
      body: [
        {
          id: EVENT_ID,
          name: 'Build Night Beirut',
          status: 'open',
          timezone: 'UTC',
          starts_at: '2030-03-10T16:00:00Z',
          ends_at: '2030-03-10T23:30:00Z',
        },
      ],
    }),
    ...routes,
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = render(
    <QueryClientProvider client={client}>
      <main>
        <Console panels={[panel]} />
      </main>
    </QueryClientProvider>,
  )
  return { mock, ...view }
}

describe('alerts panel (E12.S3)', () => {
  it('is registered on the console, first and across both columns', () => {
    expect(panel).toMatchObject({ id: 'alerts', title: 'Alerts', wide: true })
    expect(consolePanels.map((p) => p.id)).toContain('alerts')
  })

  it('explains an empty list, and a refusal', async () => {
    const { container, unmount } = renderPanel({
      [`GET ${ALERTS_URL}`]: () => ({ body: makeAlerts() }),
    })
    expect(await screen.findByText('Nothing needs you right now')).toBeVisible()
    expect(screen.getByText(/go to the event’s managers by email/)).toBeVisible()
    expect(await axe(container)).toHaveNoViolations()
    unmount()

    renderPanel({ [`GET ${ALERTS_URL}`]: () => problem(403, 'forbidden') })
    expect(await screen.findByRole('alert')).toHaveTextContent("can't manage this event")
  })

  it('lists alerts, says when one was not emailed', async () => {
    const { container } = renderPanel({
      [`GET ${ALERTS_URL}`]: () => ({
        body: makeAlerts({
          alerts: [
            quotaAlert(),
            quotaAlert({
              id: 'a-upstream',
              kind: 'upstream_unhealthy',
              subject: 'anthropic-1',
              team_id: null,
              team_name: null,
              headline: 'An AI provider connection is failing (anthropic-1)',
              platform: true,
            }),
            quotaAlert({
              id: 'a-old',
              headline: 'Beacon has used 80% of its AI budget',
              active: false,
              cleared_at: '2030-03-10T18:30:00Z',
              sent: false,
              suppressed_reason: 'cooldown',
            }),
          ],
        }),
      }),
    })
    const list = await screen.findByRole('list', { name: 'Alerts' })
    expect(within(list).getByText('Lamplight has used 80% of its AI budget')).toBeVisible()
    expect(within(list).getAllByText('Still happening')).toHaveLength(2)
    expect(within(list).getByText('Cleared')).toBeVisible()
    expect(within(list).getByText('All events')).toBeVisible()
    expect(within(list).getByText(/Not emailed yet/)).toBeVisible()
    expect(await axe(container)).toHaveNoViolations()
  })

  it('flags a misused sign-in, pauses the builder and signs the computer out', async () => {
    const user = userEvent.setup()
    let flag = tokenFlag()
    const suspendUrl = `/api/events/${EVENT_ID}/teams/${TEAM_ID}/members/${DANIEL_ID}/suspend`
    const revokeUrl = `${ALERTS_URL}/tokens/${TOKEN_ID}/revoke`
    const { mock, container } = renderPanel({
      [`GET ${ALERTS_URL}`]: () => ({ body: makeAlerts({ token_flags: [flag] }) }),
      [`POST ${suspendUrl}`]: () => {
        flag = { ...flag, builder_paused: true }
        return { body: { changed: true, access: {} } }
      },
      [`POST ${revokeUrl}`]: () => {
        flag = { ...flag, signed_out: true }
        return { body: { signed_out: true, changed: true } }
      },
    })
    const flags = await screen.findByRole('list', { name: 'Sign-ins that look misused' })
    expect(within(flags).getByText(/Used from 3 networks/)).toBeVisible()
    expect(within(flags).getByText(/daniels-laptop/)).toBeVisible()
    expect(await axe(container)).toHaveNoViolations()

    await user.click(within(flags).getByRole('button', { name: 'Pause AI for Daniel Saad' }))
    await user.click(await screen.findByRole('button', { name: 'Pause AI' }))
    await waitFor(() => {
      expect(within(flags).getByText('AI paused')).toBeVisible()
    })
    expect(callTo(mock, suspendUrl).headers.get('X-CSRF-Token')).toBe(CSRF)

    await user.click(within(flags).getByRole('button', { name: "Sign out Daniel Saad's computer" }))
    await user.click(await screen.findByRole('button', { name: 'Sign out' }))
    await waitFor(() => {
      expect(within(flags).getByText('Signed out')).toBeVisible()
    })
    expect(callTo(mock, revokeUrl).count).toBe(1)
    expect(within(flags).queryByRole('button', { name: /Sign out/ })).toBeNull()
  })

  it('sets the chat webhook without ever showing it again, tests and removes it', async () => {
    const user = userEvent.setup()
    let configured = false
    const hookUrl = `${ALERTS_URL}/webhook`
    const { mock } = renderPanel({
      [`GET ${ALERTS_URL}`]: () => ({
        body: makeAlerts({
          webhook: { configured, set_at: configured ? '2030-03-10T18:00:00Z' : null },
        }),
      }),
      [`PUT ${hookUrl}`]: () => {
        configured = true
        return { body: { configured: true, set_at: '2030-03-10T18:00:00Z' } }
      },
      [`POST ${hookUrl}/test`]: () => ({ body: { sent: true } }),
      [`DELETE ${hookUrl}`]: () => {
        configured = false
        return { body: { configured: false, set_at: null } }
      },
    })
    const field = await screen.findByLabelText('Webhook address')
    expect(field).toHaveAttribute('type', 'password')
    await user.type(field, SECRET_HOOK)
    await user.click(screen.getByRole('button', { name: 'Save webhook' }))
    expect(await screen.findByText(/Saved. Send a test message/)).toBeVisible()
    expect(callTo(mock, hookUrl).body).toEqual({ url: SECRET_HOOK })
    expect(await screen.findByLabelText('Replace the webhook address')).toHaveValue('')
    expect(document.body.textContent).not.toContain(SECRET_HOOK)

    await user.click(screen.getByRole('button', { name: 'Send a test message' }))
    expect(await screen.findByText(/Test message sent/)).toBeVisible()
    await user.click(screen.getByRole('button', { name: 'Remove webhook' }))
    expect(await screen.findByText(/Alerts now go by email only/)).toBeVisible()
  })

  it('shows what the server said about a bad webhook address', async () => {
    const user = userEvent.setup()
    renderPanel({
      [`GET ${ALERTS_URL}`]: () => ({ body: makeAlerts() }),
      [`PUT ${ALERTS_URL}/webhook`]: () => ({
        status: 422,
        body: {
          detail: {
            code: 'invalid_webhook',
            message: 'Use the full webhook address, starting with https://.',
          },
        },
      }),
    })
    await user.type(await screen.findByLabelText('Webhook address'), 'not-a-url')
    await user.click(screen.getByRole('button', { name: 'Save webhook' }))
    expect(await screen.findByText(/starting with https/)).toBeVisible()
    expect(screen.getByLabelText('Webhook address')).toHaveValue('')
  })
})
