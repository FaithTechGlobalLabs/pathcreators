import { mkdirSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

import { expect, test } from '@playwright/test'

import { gotoReady, preparePage, scan, signedOutSession, THEMES } from './fixtures'

/**
 * The public "Built with AI" page (/built-with-ai): opens without signing in, axe-clean in both
 * themes at desktop and phone size, fits a 320px screen, works from the keyboard and holds still
 * with reduced motion, and is linked from the sign-in page. With PC_SCREENSHOTS=1 it also saves
 * full-page screenshots under the git-ignored .run/build-story-screenshots/ at the repo root.
 */
const PATH = '/built-with-ai'
const shotsDir = join(dirname(fileURLToPath(import.meta.url)), '../../.run/build-story-screenshots')

for (const theme of THEMES) {
  test.describe(`built with AI, ${theme} theme`, () => {
    test('opens signed out and has no axe violations', async ({ page }, testInfo) => {
      await preparePage(page, theme, { session: signedOutSession })
      await gotoReady(page, PATH, theme)
      await expect(page).toHaveURL(new RegExp(`${PATH}$`))
      await expect(page.getByRole('heading', { level: 1 })).toContainText('Planned for')
      for (const name of [
        'Before the first line of code',
        'The plan against the clock',
        'What was built',
        "How it's tested",
        'About these numbers',
      ]) {
        await expect(page.getByRole('heading', { level: 2, name })).toBeVisible()
      }
      await expect(page.getByRole('figure')).toBeVisible()
      const { violations } = await scan(page)
      expect(violations, JSON.stringify(violations, null, 2)).toEqual([])

      if (process.env.PC_SCREENSHOTS) {
        mkdirSync(shotsDir, { recursive: true })
        await page.screenshot({
          path: join(shotsDir, `built-with-ai-${testInfo.project.name}-${theme}.png`),
          fullPage: true,
          animations: 'disabled',
        })
      }
    })
  })
}

test('fits a 320px screen without sideways scrolling', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 640 })
  await preparePage(page, 'dark', { session: signedOutSession })
  await gotoReady(page, PATH, 'dark')
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  )
  expect(overflow).toBeLessThanOrEqual(0)
  const { violations } = await scan(page)
  expect(violations, JSON.stringify(violations, null, 2)).toEqual([])
})

test('the in-page links work from the keyboard', async ({ page }) => {
  await preparePage(page, 'light', { session: signedOutSession })
  await gotoReady(page, PATH, 'light')
  const toChart = page.getByRole('link', { name: /see the plan against the clock/ })
  await toChart.focus()
  await expect(toChart).toBeFocused()
  // The ring on the yellow panel is drawn in the panel's text colour, so it stays visible.
  const ring = await toChart.evaluate((el) => getComputedStyle(el).boxShadow)
  expect(ring).not.toBe('none')
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(/#effort$/)
  await expect(page.getByRole('heading', { name: 'The plan against the clock' })).toBeInViewport()
})

test('the sign-in page links to it, and the link works from the keyboard', async ({ page }) => {
  await preparePage(page, 'dark', { session: signedOutSession })
  await gotoReady(page, '/sign-in', 'dark')
  const link = page.getByRole('link', { name: 'How PathCreators was built' })
  await link.focus()
  await expect(link).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(new RegExp(`${PATH}$`))
  await expect(page.getByRole('heading', { level: 1 })).toContainText('Planned for')
})

test('nothing moves with reduced motion', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await preparePage(page, 'dark', { session: signedOutSession })
  await gotoReady(page, PATH, 'dark')
  const running = await page.evaluate(
    () => document.getAnimations().filter((a) => a.playState === 'running').length,
  )
  expect(running).toBe(0)
})
