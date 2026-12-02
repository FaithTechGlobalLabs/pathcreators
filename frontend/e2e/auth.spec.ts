import { expect, test } from '@playwright/test'

import {
  eventManagerSession,
  gotoReady,
  preparePage,
  scan,
  signedOutSession,
  THEMES,
} from './fixtures'
import { accountButton, openAccountMenu, openNav } from './shell-helpers'

/**
 * Sign-in screens (E04.S1.T4) with the API answered by the test: axe in both themes at desktop
 * and phone size, and the role-aware header. The live flow against a running stack, with the
 * email read from Mailpit, is auth-demo.spec.ts.
 */
const TOKEN = 'abcdefghijklmnopqrstuvwxyz0123456789ABCDEFG'

/** One Creator sign-in, as GET /api/creator/sign-ins lists it. */
const SIGN_IN = {
  id: 'si-1',
  client_name: 'Creator 0.3.0 on macOS (arm64)',
  device_name: 'dans-macbook',
  team: { id: 'team-1', name: 'Lamplight', status: 'approved' },
  event_id: 'ev-1',
  event_name: 'Build Night',
  created_at: '2030-03-10T16:05:00Z',
  last_used_at: '2030-03-10T17:00:00Z',
  access_ends_at: '2030-03-10T22:30:00Z',
  active: true,
}

for (const theme of THEMES) {
  test.describe(`sign-in screens, ${theme} theme`, () => {
    test('enter email, then check your email: no axe violations', async ({ page }) => {
      await preparePage(page, theme, { session: signedOutSession })
      await page.route('**/api/auth/sign-in', (route) =>
        route.fulfill({ status: 202, json: { status: 'check_email' } }),
      )
      await gotoReady(page, '/sign-in', theme)
      await expect(page.getByRole('heading', { name: 'Sign in to PathCreators' })).toBeVisible()
      expect((await scan(page)).violations).toEqual([])

      await page.getByRole('button', { name: 'Email me a code' }).click()
      await expect(page.getByText(/like maya@example.org/)).toBeVisible()
      expect((await scan(page)).violations).toEqual([])

      await page.getByRole('textbox', { name: 'Email address' }).fill('maya@example.org')
      await page.getByRole('button', { name: 'Email me a code' }).click()
      await expect(page.getByRole('heading', { name: 'Check your email' })).toBeVisible()
      await expect(page.getByRole('group', { name: '6-digit code' })).toBeVisible()
      await expect(page.getByRole('textbox', { name: 'Digit 1 of 6' })).toBeFocused()
      expect((await scan(page)).violations).toEqual([])
    })

    test('the password tab and the forgot-password sheet: no axe violations', async ({ page }) => {
      await preparePage(page, theme, { session: signedOutSession })
      await gotoReady(page, '/sign-in', theme)
      await page.getByRole('tab', { name: 'Password' }).click()
      await expect(page.getByRole('button', { name: 'Show password' })).toBeVisible()
      expect((await scan(page)).violations).toEqual([])

      await page.getByRole('button', { name: 'Forgot password?' }).click()
      const sheet = page.getByRole('dialog', { name: 'Forgot your password?' })
      await expect(sheet).toBeVisible()
      expect((await scan(page)).violations).toEqual([])
      await sheet.getByRole('button', { name: 'Email me a code instead' }).click()
      await expect(sheet).toBeHidden()
      await expect(page.getByRole('tab', { name: 'Email me a link or code' })).toHaveAttribute(
        'aria-selected',
        'true',
      )
      await expect(page.getByRole('textbox', { name: 'Email address' })).toBeFocused()
    })

    test('the account-deleted end screen: no axe violations', async ({ page }) => {
      await preparePage(page, theme, { session: signedOutSession })
      await gotoReady(page, '/account-deleted', theme)
      await expect(page.getByRole('heading', { name: 'Your account is deleted' })).toBeVisible()
      await expect(page.getByRole('link', { name: 'Back to the start' })).toBeVisible()
      expect((await scan(page)).violations).toEqual([])
    })

    test('the link confirm page: no axe violations, token gone from the URL', async ({ page }) => {
      await preparePage(page, theme, { session: signedOutSession })
      await page.route('**/api/auth/sign-in/link/preview', (route) =>
        route.fulfill({ json: { email_hint: 'm***@example.org' } }),
      )
      await gotoReady(page, `/sign-in/link#token=${TOKEN}`, theme)
      await expect(page.getByRole('button', { name: 'Sign in' })).toBeVisible()
      await expect(page.getByTestId('link-email')).toHaveText('m***@example.org')
      expect(page.url()).not.toContain(TOKEN)
      expect((await scan(page)).violations).toEqual([])
    })

    test('your account page, its devices and its dialogs: no axe violations', async ({ page }) => {
      await preparePage(page, theme)
      await page.route('**/api/privacy/me/deletion', (route) =>
        route.fulfill({ json: { can_delete: true, blockers: [] } }),
      )
      await page.route('**/api/privacy/me/deletion/code', (route) =>
        route.fulfill({ status: 202, json: { status: 'check_email' } }),
      )
      await page.route('**/api/creator/sign-ins', (route) =>
        route.fulfill({ json: { sign_ins: [SIGN_IN] } }),
      )
      await gotoReady(page, '/account', theme)
      await expect(page.getByRole('heading', { name: 'Your account', level: 1 })).toBeVisible()
      await expect(
        page.getByRole('list', { name: 'Computers signed in to Creator' }).getByRole('listitem'),
      ).toHaveCount(1)
      await expect(page.getByRole('button', { name: 'Save name' })).toBeDisabled()
      expect((await scan(page)).violations).toEqual([])

      await page.getByRole('button', { name: 'Sign out dans-macbook' }).click()
      const revoke = page.getByRole('dialog', { name: 'Sign out this computer?' })
      await expect(revoke).toBeVisible()
      expect((await scan(page)).violations).toEqual([])
      await revoke.getByRole('button', { name: 'Cancel' }).click()
      await expect(revoke).toBeHidden()

      await page.getByRole('button', { name: 'Delete my account' }).click()
      const dialog = page.getByRole('dialog', { name: 'Delete your account?' })
      await dialog.getByRole('button', { name: 'Email me a code' }).click()
      await expect(dialog.getByRole('group', { name: '6-digit code' })).toBeVisible()
      await expect(dialog.getByRole('button', { name: 'Delete my account' })).toBeDisabled()
      expect((await scan(page)).violations).toEqual([])
    })

    test('a page you cannot open: no axe violations', async ({ page }) => {
      await preparePage(page, theme, {
        session: {
          ...eventManagerSession,
          user: { ...eventManagerSession.user, roles: ['participant'] },
        },
      })
      await gotoReady(page, '/console', theme)
      await expect(page.getByRole('heading', { name: "You can't open this page" })).toBeVisible()
      expect((await scan(page)).violations).toEqual([])
    })
  })
}

test('the header shows who is signed in and their role', async ({ page }, testInfo) => {
  await preparePage(page, 'dark')
  await gotoReady(page, '/', 'dark')
  const nav = await openNav(page, testInfo)
  const me = accountButton(page, 'Sam Event')
  await expect(me).toContainText('Event manager')
  await expect(nav.getByRole('link', { name: /^Console/ })).toBeVisible()
  expect((await scan(page)).violations).toEqual([])
  await page.keyboard.press('Escape')
  const menu = await openAccountMenu(page, testInfo, 'Sam Event')
  await expect(menu.getByRole('menuitem', { name: 'Sign out' })).toBeVisible()
})

test('signed out: no console link, and the console asks you to sign in', async ({ page }) => {
  await preparePage(page, 'dark', { session: signedOutSession })
  await gotoReady(page, '/', 'dark')
  await expect(page.getByRole('link', { name: /^Console/ })).toHaveCount(0)
  await page.goto('/console')
  await expect(page).toHaveURL(/\/sign-in\?next=%2Fconsole$/)
  await expect(page.getByRole('heading', { name: 'Sign in to PathCreators' })).toBeVisible()
})
