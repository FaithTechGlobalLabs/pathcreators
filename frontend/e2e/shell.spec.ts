import { expect, test } from '@playwright/test'

import { gotoReady, preparePage, THEME_STORAGE_KEY } from './fixtures'

test.describe('app shell', () => {
  test('dark is the default theme and the toggle choice survives a reload', async ({ page }) => {
    await page.route('**/api/health', (route) =>
      route.fulfill({
        json: {
          status: 'healthy',
          version: '0',
          environment: 'e2e',
          database: { status: 'connected', schema_revision: null, latency_ms: null },
        },
      }),
    )
    await page.goto('/')
    await expect(page.locator('html')).toHaveClass(/\bdark\b/)
    const darkBg = await page.evaluate(() => getComputedStyle(document.body).backgroundColor)
    expect(darkBg).toBe('rgb(0, 0, 0)')

    await page.getByRole('button', { name: 'Switch to light theme' }).click()
    await expect(page.locator('html')).toHaveClass(/\blight\b/)
    expect(await page.evaluate((key) => localStorage.getItem(key), THEME_STORAGE_KEY)).toBe('light')

    await page.reload()
    await expect(page.locator('html')).toHaveClass(/\blight\b/)
    const lightBg = await page.evaluate(() => getComputedStyle(document.body).backgroundColor)
    expect(lightBg).toBe('rgb(250, 250, 250)')
    await expect(page.getByRole('button', { name: 'Switch to dark theme' })).toBeVisible()
  })

  test('the skip link is the first stop and moves focus to the main content', async ({ page }) => {
    await preparePage(page, 'dark')
    await gotoReady(page, '/', 'dark')
    await page.keyboard.press('Tab')
    const skip = page.getByRole('link', { name: 'Skip to main content' })
    await expect(skip).toBeFocused()
    await expect(skip).toBeInViewport()
    await page.keyboard.press('Enter')
    await expect(page.getByRole('main')).toBeFocused()
  })

  for (const [theme, ring] of [
    ['dark', 'rgb(255, 245, 56)'],
    ['light', 'rgb(199, 80, 0)'],
  ] as const) {
    test(`focused controls show the ring token (${theme})`, async ({ page }) => {
      await preparePage(page, theme)
      await gotoReady(page, '/gallery', theme)
      // The wordmark is the second Tab stop, after the skip link.
      await page.keyboard.press('Tab')
      await page.keyboard.press('Tab')
      const wordmark = page.getByRole('link', { name: 'PathCreators', exact: true })
      await expect(wordmark).toBeFocused()
      expect(await wordmark.evaluate((el) => getComputedStyle(el).boxShadow)).toContain(ring)

      const button = page.getByRole('button', { name: 'Create repository' }).first()
      await button.focus()
      await page.keyboard.press('Shift+Tab')
      await page.keyboard.press('Tab')
      await expect(button).toBeFocused()
      expect(await button.evaluate((el) => getComputedStyle(el).boxShadow)).toMatch(/rgb\(/)
    })
  }

  test('the header links back to Pathfinder', async ({ page }, testInfo) => {
    await preparePage(page, 'dark')
    await gotoReady(page, '/', 'dark')
    if (testInfo.project.name === 'phone') await page.getByRole('button', { name: 'Menu' }).click()
    await expect(page.getByRole('link', { name: 'Pathfinder' })).toHaveAttribute(
      'href',
      'https://pathfinder.faithtech.com',
    )
    await expect(page.getByRole('link', { name: 'PathCreators', exact: true })).toBeVisible()
  })

  test('the layout fits the screen without sideways scrolling', async ({ page }) => {
    await preparePage(page, 'dark')
    for (const path of ['/', '/gallery']) {
      await gotoReady(page, path, 'dark')
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
      )
      expect(overflow, path).toBeLessThanOrEqual(0)
    }
  })

  test('phones get a menu button; desktops show the navigation', async ({ page }, testInfo) => {
    await preparePage(page, 'dark')
    await gotoReady(page, '/', 'dark')
    const nav = page.getByRole('navigation', { name: 'Main' })
    const menu = page.getByRole('button', { name: 'Menu' })
    if (testInfo.project.name === 'desktop') {
      await expect(menu).toBeHidden()
      await expect(nav).toBeVisible()
      return
    }
    await expect(nav).toBeHidden()
    await expect(menu).toHaveAttribute('aria-expanded', 'false')
    await menu.click()
    await expect(menu).toHaveAttribute('aria-expanded', 'true')
    await expect(nav).toBeVisible()
    await nav.getByRole('link', { name: 'Console' }).click()
    await expect(page).toHaveURL(/\/console$/)
    await expect(nav).toBeHidden()
    await menu.click()
    await page.goBack()
    await expect(page).toHaveURL(/\/$/)
    await expect(nav).toBeHidden()
    await menu.click()
    await page.keyboard.press('Escape')
    await expect(nav).toBeHidden()
  })

  test('the health status page still reports the API', async ({ page }) => {
    await preparePage(page, 'light')
    await gotoReady(page, '/', 'light')
    await expect(page.getByTestId('health-status')).toHaveText('API: healthy · DB: connected')
  })

  test('the gallery is reachable but not linked in the production build', async ({ page }) => {
    await preparePage(page, 'dark')
    await gotoReady(page, '/gallery', 'dark')
    await expect(page.getByRole('heading', { level: 1, name: 'Component gallery' })).toBeVisible()
    test.skip(Boolean(process.env.PC_E2E_BASE_URL), 'an external stack may be a dev build')
    await expect(page.getByRole('link', { name: 'Components' })).toHaveCount(0)
  })
})
