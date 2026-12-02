import { expect, test, type Page } from '@playwright/test'

import { eventManagerSession, gotoReady, preparePage, scan, signedOutSession } from './fixtures'
import { openNav } from './shell-helpers'

/**
 * The user guide inside the app (docs/guide, served at /guide/ by Vite and nginx): the signed-in
 * sidebar's "Help guide" opens the tutorial for your role, the public footer links to it, its
 * pages load with their screenshots, and its screenshot viewer works by mouse, keyboard and
 * screen reader. Set PC_GUIDE_SHOTS to a folder to save screenshots of the viewer.
 */

const builderSession = {
  ...eventManagerSession,
  user: { ...eventManagerSession.user, display_name: 'Daniel Builder', roles: ['participant'] },
}

async function mockHome(page: Page, role: string) {
  await page.route('**/api/me/home', (route) =>
    route.fulfill({ json: { role, team: null, other_teams: 0, managed_events: null } }),
  )
}

/** Every screenshot on the page has loaded (lazy ones too). */
async function expectImagesLoaded(page: Page) {
  const count = await page.locator('main img').count()
  expect(count).toBeGreaterThan(0)
  await page.evaluate(() => {
    for (const img of document.querySelectorAll('main img')) img.setAttribute('loading', 'eager')
  })
  await page.waitForFunction(
    () =>
      [...document.querySelectorAll('main img')].every((img) => (img as HTMLImageElement).complete),
    undefined,
    { timeout: 15_000 },
  )
  const broken = await page.evaluate(() =>
    [...document.querySelectorAll<HTMLImageElement>('main img')]
      .filter((img) => img.naturalWidth === 0)
      .map((img) => img.getAttribute('src')),
  )
  expect(broken).toEqual([])
}

test('the sidebar Help guide opens the builder tutorial, with its screenshots', async ({
  page,
}, info) => {
  await preparePage(page, 'dark', { session: builderSession })
  await mockHome(page, 'builder')
  await gotoReady(page, '/', 'dark')
  await openNav(page, info)
  const link = page.getByRole('link', { name: 'Help guide' })
  await expect(link).toHaveAttribute('href', '/guide/tutorials/builder.html')
  await link.click()
  await expect(page).toHaveURL(/\/guide\/tutorials\/builder\.html$/)
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
  await expectImagesLoaded(page)
  // And back to the app.
  await expect(page.getByRole('link', { name: 'Back to PathCreators' })).toHaveAttribute(
    'href',
    '/',
  )
})

test('the public footer links to the guide, which opens at its start page', async ({ page }) => {
  await preparePage(page, 'light', { session: signedOutSession })
  await gotoReady(page, '/', 'light')
  const footer = page.getByRole('contentinfo')
  await footer.getByRole('link', { name: 'Guide' }).click()
  await expect(page).toHaveURL(/\/guide\/$/)
  await expect(page.getByRole('heading', { level: 1 })).toContainText('PathCreators')
})

test('a guide page that does not exist is a real 404, not the app', async ({ page }) => {
  const response = await page.goto('/guide/no-such-page.html')
  expect(response?.status()).toBe(404)
  await expect(page.locator('#root')).toHaveCount(0)
})

for (const theme of ['light', 'dark'] as const) {
  test(`the screenshot viewer, ${theme} theme: navigation, caption, keyboard, focus, axe`, async ({
    page,
  }, info) => {
    await page.addInitScript((t) => {
      localStorage.setItem('pc-guide-theme', t)
    }, theme)
    await page.goto('/guide/how-to/organiser/approve-or-reject-teams.html')
    const shots = page.locator('main a[data-zoom]')
    const total = await shots.count()
    expect(total).toBeGreaterThan(2)
    expect((await scan(page)).violations).toEqual([])

    const second = shots.nth(1)
    await second.scrollIntoViewIfNeeded()
    await second.click()
    // Named by its counter ("Screenshot 2 of 5"), which changes as you move.
    await expect(
      page.getByRole('dialog', { name: `Screenshot 2 of ${String(total)}` }),
    ).toBeVisible()
    const viewer = page.locator('dialog.lightbox')
    await expect(viewer.locator('.lb-count')).toHaveText(`2 of ${String(total)}`)
    // The caption: the step the screenshot belongs to, and what it shows.
    const caption = viewer.locator('#lb-caption')
    await expect(caption).toContainText(/^Step \d+ · /)
    const alt = await second.locator('img').getAttribute('alt')
    await expect(caption).toContainText(alt ?? '')
    // Focus is inside the viewer.
    await expect(viewer.getByRole('button', { name: 'Next screenshot' })).toBeFocused()

    // The full-size image, as large as fits but never upscaled.
    const img = viewer.locator('.lb-img')
    await expect
      .poll(() => img.evaluate((el: HTMLImageElement) => el.complete && el.naturalWidth > 0))
      .toBe(true)
    const size = await img.evaluate((el: HTMLImageElement) => ({
      natural: el.naturalWidth,
      shown: el.getBoundingClientRect().width,
    }))
    expect(size.shown).toBeLessThanOrEqual(size.natural + 1)

    // axe waits for the viewer to finish fading in; the screenshot comes after it.
    expect((await scan(page)).violations).toEqual([])
    if (process.env.PC_GUIDE_SHOTS) {
      await page.screenshot({
        path: `${process.env.PC_GUIDE_SHOTS}/lightbox-e2e-${info.project.name}-${theme}.png`,
      })
    }

    // Next and Previous: the buttons and the arrow keys, wrapping at the ends.
    await viewer.getByRole('button', { name: 'Next screenshot' }).click()
    await expect(viewer.locator('.lb-count')).toHaveText(`3 of ${String(total)}`)
    await page.keyboard.press('ArrowLeft')
    await expect(viewer.locator('.lb-count')).toHaveText(`2 of ${String(total)}`)
    await page.keyboard.press('ArrowLeft')
    await page.keyboard.press('ArrowLeft')
    await expect(viewer.locator('.lb-count')).toHaveText(`${String(total)} of ${String(total)}`)
    await page.keyboard.press('ArrowRight')
    await expect(viewer.locator('.lb-count')).toHaveText(`1 of ${String(total)}`)
    await viewer.getByRole('button', { name: 'Previous screenshot' }).click()
    await expect(viewer.locator('.lb-count')).toHaveText(`${String(total)} of ${String(total)}`)

    // Tab stays inside the viewer.
    for (let i = 0; i < 4; i++) {
      await page.keyboard.press('Tab')
      expect(await page.evaluate(() => Boolean(document.activeElement?.closest('dialog')))).toBe(
        true,
      )
    }

    // Escape closes it, and focus goes back to the screenshot that opened it.
    await page.keyboard.press('Escape')
    await expect(page.locator('dialog.lightbox')).toBeHidden()
    await expect(second).toBeFocused()

    // The close button closes it too.
    await second.press('Enter')
    await expect(page.locator('dialog.lightbox')).toBeVisible()
    await page.getByRole('button', { name: 'Close the screenshot viewer' }).click()
    await expect(page.locator('dialog.lightbox')).toBeHidden()
    await expect(second).toBeFocused()
  })
}

test('the screens reference shows thumbnails and opens the full-size screen', async ({ page }) => {
  await page.goto('/guide/reference/screens.html')
  const first = page.locator('main a.zoom.thumb').first()
  const thumb = await first.locator('img').getAttribute('src')
  expect(thumb).toMatch(/\.thumb\.png$/)
  await first.scrollIntoViewIfNeeded()
  await first.click()
  const img = page.locator('dialog.lightbox .lb-img')
  await expect
    .poll(() => img.evaluate((el: HTMLImageElement) => el.complete && el.naturalWidth))
    .toBe(1440)
  expect(await img.getAttribute('src')).not.toMatch(/\.thumb\./)
})
