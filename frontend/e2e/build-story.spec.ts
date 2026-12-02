import { mkdirSync, readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

import { expect, test, type Page } from '@playwright/test'

import {
  eventManagerSession,
  gotoReady,
  preparePage,
  scan,
  signedOutSession,
  THEMES,
} from './fixtures'

/**
 * The public "How this was built" page (/how-this-was-built, formerly /built-with-ai, which now
 * redirects): opens without signing in, axe-clean in both themes at desktop and phone size once
 * its scroll scenes have played through, fits a 320px screen, works from the keyboard, is still
 * and final with reduced motion, falls back to its script driver where CSS scroll timelines are
 * missing, and is linked from the home and sign-in pages. With PC_SCREENSHOTS=1 it also saves
 * full-page screenshots under the git-ignored .run/build-story-screenshots/ at the repo root.
 */
const PATH = '/how-this-was-built'
const OLD_PATH = '/built-with-ai'
const here = dirname(fileURLToPath(import.meta.url))
const shotsDir = join(here, '../../.run/build-story-screenshots')
const stats = JSON.parse(
  readFileSync(join(here, '../src/features/build-story/build-stats.json'), 'utf8'),
) as {
  code: { total_lines: number }
  tests: { total: number }
  effort: { calendar_speedup: number | null }
}
const count = (value: number) => new Intl.NumberFormat('en-US').format(value)

/** Scroll down the whole page half a screen at a time, as a reader would, ending at the foot. */
async function scrollThrough(page: Page) {
  const { height, step } = await page.evaluate(() => ({
    height: document.documentElement.scrollHeight,
    step: Math.round(window.innerHeight / 2),
  }))
  for (let y = 0; y <= height; y += step) {
    await page.evaluate((top) => {
      window.scrollTo(0, top)
    }, y)
    await page.waitForTimeout(30)
  }
  await page.evaluate(() => {
    window.scrollTo(0, document.documentElement.scrollHeight)
  })
}

/** Pretend the browser has no CSS scroll timelines, so the script driver runs. */
async function withoutScrollTimelines(page: Page) {
  await page.addInitScript(() => {
    const supports = CSS.supports.bind(CSS)
    CSS.supports = (...args: [string, string?]) =>
      args.join(' ').includes('animation-timeline') ? false : supports(...(args as [string]))
  })
}

for (const theme of THEMES) {
  test.describe(`how this was built, ${theme} theme`, () => {
    test('opens signed out and is axe-clean after scrolling through', async ({
      page,
    }, testInfo) => {
      await preparePage(page, theme, { session: signedOutSession })
      await gotoReady(page, PATH, theme)
      await expect(page).toHaveURL(new RegExp(`${PATH}$`))
      await expect(page.locator('.build-story')).toHaveAttribute('data-motion', 'timeline')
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

      // At the foot of the page, every scene has played to its end...
      await scrollThrough(page)
      const atFoot = await scan(page)
      expect(atFoot.violations, JSON.stringify(atFoot.violations, null, 2)).toEqual([])
      // ...and back at the top, the hero is whole again and the rest waits below.
      await page.evaluate(() => {
        window.scrollTo(0, 0)
      })
      const atTop = await scan(page)
      expect(atTop.violations, JSON.stringify(atTop.violations, null, 2)).toEqual([])

      if (process.env.PC_SCREENSHOTS) {
        mkdirSync(shotsDir, { recursive: true })
        await page.screenshot({
          path: join(shotsDir, `how-this-was-built-${testInfo.project.name}-${theme}.png`),
        })
      }
    })
  })
}

test('the old address redirects, keeping the section', async ({ page }) => {
  await preparePage(page, 'light', { session: signedOutSession })
  await gotoReady(page, '/sign-in', 'light')
  await gotoReady(page, `${OLD_PATH}#credits`, 'light')
  await expect(page).toHaveURL(new RegExp(`${PATH}#credits$`))
  await expect(page.getByRole('heading', { level: 1 })).toContainText('Planned for')
  // Replaced, not pushed: Back goes to the page before, not to the old address.
  await page.goBack()
  await expect(page).toHaveURL(/\/sign-in$/)
})

test('fits a 320px screen without sideways scrolling, all the way down', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 640 })
  await preparePage(page, 'dark', { session: signedOutSession })
  await gotoReady(page, PATH, 'dark')
  await scrollThrough(page)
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
  // Focus inside a scene shows it finished: the panel is fully open, the card in place.
  await expect(page.locator('#credits')).toHaveCSS('animation-name', 'none')
  // The ring on the yellow panel is drawn in the panel's text colour, so it stays visible.
  const ring = await toChart.evaluate((el) => getComputedStyle(el).boxShadow)
  expect(ring).not.toBe('none')
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(/#effort$/)
  await expect(page.getByRole('heading', { name: 'The plan against the clock' })).toBeInViewport()

  const toCredits = page.getByRole('link', { name: /See who did what/ })
  await toCredits.focus()
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(/#credits$/)
  await expect(
    page.getByRole('heading', { name: 'Before the first line of code' }),
  ).toBeInViewport()
})

test('the landing page links to it', async ({ page }) => {
  await preparePage(page, 'light', { session: signedOutSession })
  await gotoReady(page, '/', 'light')
  await page.getByRole('link', { name: 'See how it was built' }).click()
  await expect(page).toHaveURL(new RegExp(`${PATH}$`))
  await expect(page.getByRole('heading', { level: 1 })).toContainText('Planned for')
})

test('the public top bar links to it, even when signed in', async ({ page }, testInfo) => {
  test.skip(testInfo.project.name === 'phone', 'the top bar keeps only the essentials on phones')
  await preparePage(page, 'light', { session: eventManagerSession })
  await gotoReady(page, PATH, 'light')
  const link = page.getByRole('banner').getByRole('link', { name: 'How it was built' })
  await expect(link).toHaveAttribute('href', PATH)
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

test('with reduced motion: still, unpinned, and the final numbers at once', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await preparePage(page, 'dark', { session: signedOutSession })
  await gotoReady(page, PATH, 'dark')
  await expect(page.locator('.build-story')).toHaveAttribute('data-motion', 'off')

  const hero = page.getByRole('region', { name: /Planned for/ })
  await expect(hero.getByText(count(stats.code.total_lines), { exact: true })).toBeVisible()
  await expect(hero.getByText(count(stats.tests.total), { exact: true })).toBeVisible()
  if (stats.effort.calendar_speedup !== null) {
    await expect(
      hero.getByText(`≈${count(stats.effort.calendar_speedup)}×`, { exact: true }),
    ).toBeVisible()
  }
  await expect(page.getByTestId('count-up')).toHaveCount(0)

  // Nothing pinned: the effort stage and the test cards are in the normal flow.
  await expect(page.locator('.bs-stage')).toHaveCSS('position', 'static')
  await expect(page.locator('.bs-pin-spacer')).toBeHidden()
  for (const card of await page.locator('.bs-stack-card').all()) {
    await expect(card).toHaveCSS('position', 'static')
  }

  // Nothing moves, before or after scrolling, and everything is in its final state.
  await scrollThrough(page)
  const moving = await page.evaluate(
    () => document.getAnimations().filter((a) => a.playState === 'running').length,
  )
  expect(moving).toBe(0)
  for (const part of await page.locator('.bs-scrub').all()) {
    await expect(part).toHaveCSS('opacity', '1')
    await expect(part).toHaveCSS('transform', 'none')
  }
})

test('without CSS scroll timelines, the script driver plays the scenes', async ({ page }) => {
  await withoutScrollTimelines(page)
  await preparePage(page, 'dark', { session: signedOutSession })
  await gotoReady(page, PATH, 'dark')
  await expect(page.locator('.build-story')).toHaveAttribute('data-motion', 'js')

  // Halfway through the pinned scene, its progress is part way and moves with the scroll.
  const effort = page.locator('#effort')
  const progress = () => effort.evaluate((el) => Number(el.style.getPropertyValue('--p')))
  const sceneTop = await effort.evaluate((el) => el.getBoundingClientRect().top + window.scrollY)
  const viewport = await page.evaluate(() => window.innerHeight)
  await page.evaluate(
    (top) => {
      window.scrollTo(0, top)
    },
    sceneTop + viewport * 0.3,
  )
  await expect.poll(progress).toBeGreaterThan(0.1)
  const before = await progress()
  expect(before).toBeLessThan(0.9)
  await page.evaluate(
    (top) => {
      window.scrollTo(0, top)
    },
    sceneTop + viewport * 0.6,
  )
  await expect.poll(progress).toBeGreaterThan(before)

  // At the foot of the page every scene has ended, and everything after the hero is visible
  // in its final place.
  await scrollThrough(page)
  await expect.poll(progress).toBe(1)
  const unfinished = await page.evaluate(() =>
    [...document.querySelectorAll<HTMLElement>('.bs-scrub')]
      .filter((el) => !el.closest('[data-scene="page"]'))
      .filter((el) => {
        const style = getComputedStyle(el)
        return (
          style.opacity !== '1' || !['none', 'matrix(1, 0, 0, 1, 0, 0)'].includes(style.transform)
        )
      })
      .map((el) => el.className),
  )
  expect(unfinished).toEqual([])
  const { violations } = await scan(page)
  expect(violations, JSON.stringify(violations, null, 2)).toEqual([])
})
