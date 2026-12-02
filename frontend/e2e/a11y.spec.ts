import { expect, test } from '@playwright/test'

import { gotoReady, preparePage, scan, THEMES } from './fixtures'

const pages = [
  { name: 'home (dashboard)', path: '/' },
  { name: 'status', path: '/status' },
  { name: 'component gallery', path: '/gallery' },
  { name: 'console', path: '/console' },
  { name: 'team page', path: '/teams/demo-team' },
  { name: 'not found', path: '/no-such-page' },
]

for (const theme of THEMES) {
  test.describe(`axe, ${theme} theme`, () => {
    for (const { name, path } of pages) {
      test(`${name} has no violations`, async ({ page }) => {
        await preparePage(page, theme)
        await gotoReady(page, path, theme)
        const { violations } = await scan(page)
        expect(violations, JSON.stringify(violations, null, 2)).toEqual([])
      })
    }

    test('an open dialog has no violations', async ({ page }) => {
      await preparePage(page, theme)
      await gotoReady(page, '/gallery', theme)
      await page.getByRole('button', { name: 'Leave team' }).first().click()
      await expect(page.getByRole('dialog')).toBeVisible()
      const { violations } = await scan(page)
      expect(violations, JSON.stringify(violations, null, 2)).toEqual([])
    })

    test('a form showing an error has no violations', async ({ page }) => {
      await preparePage(page, theme)
      await gotoReady(page, '/gallery', theme)
      await page.getByRole('button', { name: 'Save team' }).first().click()
      await expect(page.getByText('Add a team name').first()).toBeVisible()
      const { violations } = await scan(page)
      expect(violations, JSON.stringify(violations, null, 2)).toEqual([])
    })

    test('the open phone menu has no violations', async ({ page }, testInfo) => {
      test.skip(testInfo.project.name !== 'phone', 'the menu button only exists on phones')
      await preparePage(page, theme)
      await gotoReady(page, '/', theme)
      await page.getByRole('button', { name: 'Open menu' }).click()
      await expect(page.getByRole('dialog', { name: 'Menu' })).toBeVisible()
      const { violations } = await scan(page)
      expect(violations, JSON.stringify(violations, null, 2)).toEqual([])
    })
  })
}
