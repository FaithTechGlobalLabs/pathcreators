import { expect, test, type Page } from '@playwright/test'

import { gotoReady, preparePage, scan, THEMES, type Theme } from './fixtures'

/**
 * /device, the `creator login` approval page (E06.S1, T-12…T-14), with the API answered by the
 * test: axe on every screen in both themes at desktop and phone size, and the approval with
 * the keyboard only. The live flow is creator-demo.spec.ts.
 */
const CODE = 'WDJB-MJHT'
const TEAM = {
  team_id: 'team-1',
  team_name: 'Lamplight',
  event_id: 'ev-1',
  event_name: 'Build Night',
  window_opens_at: '2030-03-10T16:00:00Z',
  window_closes_at: '2030-03-10T21:30:00Z',
  access_ends_at: '2030-03-10T22:30:00Z',
  hard_expires_at: '2030-03-11T22:00:00Z',
}

function request(overrides: object = {}) {
  return {
    user_code: CODE,
    client_name: 'Creator 0.3.0 on macOS (arm64)',
    device_name: 'dans-macbook',
    requested_at: new Date().toISOString(),
    expires_at: new Date(Date.now() + 600_000).toISOString(),
    same_network: true,
    teams: [TEAM],
    blocked: [],
    ...overrides,
  }
}

async function open(page: Page, theme: Theme, lookup: object | null, hash = `#code=${CODE}`) {
  await preparePage(page, theme)
  await page.route('**/api/creator/device/lookup', (route) =>
    lookup
      ? route.fulfill({ json: lookup })
      : route.fulfill({
          status: 404,
          json: { detail: { code: 'code_not_found', message: "We can't find that code." } },
        }),
  )
  await page.route('**/api/creator/device/approve', (route) =>
    route.fulfill({
      json: { status: 'approved', team_name: 'Lamplight', event_name: 'Build Night' },
    }),
  )
  await page.route('**/api/creator/device/deny', (route) =>
    route.fulfill({ json: { status: 'denied' } }),
  )
  await gotoReady(page, `/device${hash}`, theme)
}

for (const theme of THEMES) {
  test.describe(`/device, ${theme} theme`, () => {
    test('typing a code, and an unknown one: no axe violations', async ({ page }) => {
      await open(page, theme, null, '')
      const input = page.getByRole('textbox', { name: 'Code from your terminal' })
      await expect(input).toBeVisible()
      expect((await scan(page)).violations).toEqual([])
      await input.fill('bcdf-ghjk')
      await page.getByRole('button', { name: 'Continue' }).click()
      await expect(page.getByRole('alert')).toHaveText("We can't find that code.")
      await expect(input).toHaveAttribute('aria-invalid', 'true')
      await expect(input).toBeFocused()
      expect((await scan(page)).violations).toEqual([])
    })

    test('review, approve, connected: no axe violations', async ({ page }) => {
      await open(page, theme, request({ same_network: false }))
      await expect(
        page.getByRole('heading', { name: 'Connect this computer to your team?' }),
      ).toBeVisible()
      await expect(page.getByText(CODE, { exact: true })).toBeAttached()
      await expect(page.getByRole('button', { name: 'Approve' })).toBeDisabled()
      expect((await scan(page)).violations).toEqual([])

      await page
        .getByRole('checkbox', { name: 'I started this sign-in myself, on my own computer' })
        .check()
      await page.getByRole('button', { name: 'Approve' }).click()
      await expect(page.getByRole('heading', { name: "You're connected" })).toBeVisible()
      await expect(page.getByRole('link', { name: 'Go to your team page' })).toHaveAttribute(
        'href',
        '/teams/team-1',
      )
      expect((await scan(page)).violations).toEqual([])
    })

    test('denied: no axe violations', async ({ page }) => {
      await open(page, theme, request())
      await page.getByRole('button', { name: 'Deny' }).click()
      await expect(page.getByRole('heading', { name: 'Sign-in denied' })).toBeVisible()
      expect((await scan(page)).violations).toEqual([])
    })

    test('not a builder: the reason and a way forward, no axe violations', async ({ page }) => {
      await open(
        page,
        theme,
        request({
          teams: [],
          blocked: [
            {
              team_id: 'team-1',
              team_name: 'Lamplight',
              event_name: 'Build Night',
              reason: 'not_builder',
            },
          ],
        }),
      )
      await expect(
        page.getByRole('heading', { name: "This computer can't connect yet" }),
      ).toBeVisible()
      await expect(page.getByRole('link', { name: 'Go to your teams' })).toBeVisible()
      await expect(page.getByRole('link', { name: "Open Lamplight's team page" })).toBeVisible()
      expect((await scan(page)).violations).toEqual([])
    })
  })
}

test('approve with the keyboard only', async ({ page }) => {
  await open(page, 'dark', request())
  const box = page.getByRole('checkbox', {
    name: 'I started this sign-in myself, on my own computer',
  })
  await expect(box).toBeVisible()
  for (let i = 0; i < 40 && !(await box.evaluate((el) => el === document.activeElement)); i++) {
    await page.keyboard.press('Tab')
  }
  await expect(box).toBeFocused()
  await page.keyboard.press('Space')
  await page.keyboard.press('Tab')
  await expect(page.getByRole('button', { name: 'Approve' })).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(page.getByRole('heading', { name: "You're connected" })).toBeVisible()
})
