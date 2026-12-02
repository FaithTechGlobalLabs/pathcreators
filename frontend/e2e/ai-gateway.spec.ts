import { expect, test, type Page } from '@playwright/test'

import { eventManagerSession, gotoReady, preparePage, scan, THEMES } from './fixtures'

/**
 * AI gateway settings (E12.S4) with the API answered by the test: axe in both themes at
 * desktop and phone size, on every tab and with the key-rotation dialog open. Admins only:
 * an event manager is turned away.
 */

const adminSession = {
  ...eventManagerSession,
  user: { ...eventManagerSession.user, roles: ['admin', 'event-manager', 'participant'] },
}

const upstreams = [
  {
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
    limits: { requests_per_minute: 50 },
    settings: {},
    health: { state: 'closed', failures: 0, last_error: '', served: 12 },
    capability: null,
  },
  {
    id: 'u-2',
    name: 'bedrock-1',
    type: 'cloud_claude',
    provider: 'bedrock',
    base_url: 'https://bedrock-runtime.us-east-1.amazonaws.com',
    credential: 'aws-bedrock',
    enabled: false,
    tier: 2,
    models: [],
    model_map: { '*': 'us.anthropic.claude-sonnet-4-5-20250929-v1:0' },
    capabilities: {},
    level: 'claude_code',
    limits: {},
    settings: { provider: 'bedrock', region: 'us-east-1' },
    health: null,
    capability: null,
  },
]

const credential = (id: string, name: string, kind: string, version: number) => ({
  id,
  name,
  kind,
  description: '',
  version,
  encryption_key_id: 'kek-1',
  created_at: '2030-01-01T10:00:00Z',
  updated_at: '2030-01-01T10:00:00Z',
  rotated_at: version > 1 ? '2030-01-02T10:00:00Z' : null,
})

const price = (id: string, model: string, status: string, from: string) => ({
  id,
  model,
  upstream: '*',
  effective_from: from,
  input_usd_per_mtok: '3.000000',
  output_usd_per_mtok: '15.000000',
  cache_write_usd_per_mtok: '3.750000',
  cache_read_usd_per_mtok: '0.300000',
  note: null,
  status,
  created_at: from,
})

const figures = {
  ai_tokens_per_hour: null,
  ai_requests_per_hour: 3000,
  ai_concurrent_builders: null,
  design_requests_per_hour: 500,
  source: 'upstream pool',
}

async function answerApi(page: Page) {
  const json = (body: unknown) => ({ json: body })
  await page.route('**/api/admin/routing/upstreams', (r) => r.fulfill(json(upstreams)))
  await page.route('**/api/admin/credentials', (r) =>
    r.fulfill(
      json([
        credential('c-1', 'pool-1', 'anthropic_api_key', 3),
        credential('c-2', 'aws-bedrock', 'cloud_credential', 1),
      ]),
    ),
  )
  await page.route('**/api/admin/ai-gateway/prices', (r) =>
    r.fulfill(
      json([
        price('p-1', 'claude-sonnet-4-5*', 'in_effect', '2026-01-01T00:00:00Z'),
        price('p-2', 'claude-opus-5-5*', 'scheduled', '2031-01-01T00:00:00Z'),
      ]),
    ),
  )
  await page.route('**/api/admin/ai-gateway/capacity', (r) =>
    r.fulfill(
      json({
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
        configured: { ...figures, source: 'settings' },
        from_upstreams: ['ai_requests_per_hour'],
        peak_factor: 2,
      }),
    ),
  )
  await page.route('**/api/admin/ai-gateway/changes*', (r) =>
    r.fulfill(
      json({
        entries: [
          {
            seq: 3,
            at: '2030-01-02T10:00:00Z',
            actor: { type: 'user', user_id: 'u-9', name: 'Amal Admin' },
            action: 'credential.rotated',
            target_type: 'credential',
            target_id: 'c-1',
            event_id: null,
            team_id: null,
            details: { name: 'pool-1', version: 3 },
          },
        ],
      }),
    ),
  )
}

for (const theme of THEMES) {
  test.describe(`AI gateway settings, ${theme} theme`, () => {
    test('every tab has no axe violations', async ({ page }) => {
      await preparePage(page, theme, { session: adminSession })
      await answerApi(page)
      await gotoReady(page, '/admin/ai-gateway', theme)
      await expect(page.getByRole('heading', { name: 'AI gateway', level: 1 })).toBeVisible()
      for (const [tab, ready] of [
        [
          'Upstream pool',
          page
            .getByRole('table', { name: 'Upstreams' })
            .or(page.getByRole('list', { name: 'Upstreams' })),
        ],
        [
          'Keys',
          page
            .getByRole('table', { name: 'Stored keys' })
            .or(page.getByRole('list', { name: 'Stored keys' })),
        ],
        ['Prices', page.getByRole('table', { name: 'Model prices' })],
        ['Capacity', page.getByRole('table', { name: 'Limits per upstream' })],
        ['Change log', page.getByRole('table', { name: 'Latest changes' })],
      ] as const) {
        await page.getByRole('tab', { name: tab }).click()
        await expect(ready).toBeVisible()
        // The tab is in the address (C-11).
        if (tab !== 'Upstream pool') await expect(page).toHaveURL(/[?&]tab=/)
        const { violations } = await scan(page)
        expect(violations, `${tab}: ${JSON.stringify(violations, null, 2)}`).toEqual([])
      }
    })

    test('the key rotation dialog has no axe violations', async ({ page }) => {
      await preparePage(page, theme, { session: adminSession })
      await answerApi(page)
      await gotoReady(page, '/admin/ai-gateway', theme)
      await page.getByRole('button', { name: 'Actions for anthropic-1' }).click()
      await page.getByRole('menuitem', { name: 'Rotate key…' }).click()
      await expect(page.getByRole('dialog', { name: 'Rotate pool-1' })).toBeVisible()
      const { violations } = await scan(page)
      expect(violations, JSON.stringify(violations, null, 2)).toEqual([])
    })
  })
}

for (const theme of THEMES) {
  test(`an add form in its side sheet, and Remove with type-to-confirm, ${theme} theme`, async ({
    page,
  }) => {
    await preparePage(page, theme, { session: adminSession })
    await answerApi(page)
    await gotoReady(page, '/admin/ai-gateway?tab=prices', theme)
    await page.getByRole('button', { name: 'Add price' }).click()
    const sheet = page.getByRole('dialog', { name: 'Add a price' })
    await expect(sheet.getByRole('form', { name: 'Add a price' })).toBeVisible()
    await expect(sheet.getByText('per million tokens').first()).toBeVisible()
    expect((await scan(page)).violations).toEqual([])
    await page.keyboard.press('Escape')

    await page.getByRole('tab', { name: 'Upstream pool' }).click()
    await page.getByRole('button', { name: 'Actions for anthropic-1' }).click()
    await page.getByRole('menuitem', { name: 'Remove…' }).click()
    const remove = page.getByRole('dialog', { name: 'Remove anthropic-1?' })
    await expect(remove.getByRole('button', { name: 'Remove' })).toBeDisabled()
    await remove.getByRole('textbox', { name: /to confirm/ }).fill('anthropic-1')
    await expect(remove.getByRole('button', { name: 'Remove' })).toBeEnabled()
    expect((await scan(page)).violations).toEqual([])
    // Cancel puts focus back on the row's menu button.
    await remove.getByRole('button', { name: 'Cancel' }).click()
    await expect(page.getByRole('button', { name: 'Actions for anthropic-1' })).toBeFocused()
  })
}

test('event managers are turned away', async ({ page }) => {
  await preparePage(page, 'light')
  await answerApi(page)
  await page.goto('/admin/ai-gateway')
  await expect(page.getByRole('heading', { name: 'AI gateway', level: 1 })).toHaveCount(0)
  await expect(page.getByRole('main')).toBeVisible()
})
