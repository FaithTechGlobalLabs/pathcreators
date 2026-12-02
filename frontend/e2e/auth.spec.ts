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
      await expect(page.getByRole('textbox', { name: '6-digit code' })).toBeFocused()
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

    test('your account page: no axe violations', async ({ page }) => {
      await preparePage(page, theme)
      await gotoReady(page, '/account', theme)
      await expect(page.getByRole('heading', { name: 'Your account' })).toBeVisible()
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
