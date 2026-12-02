import { expect, test, type Locator, type Page } from '@playwright/test'

import { gotoReady, preparePage, scan, THEMES } from './fixtures'
import {
  INVITE_TOKEN,
  KEY_PAGES,
  keyPageReady,
  mockKeyFlows,
  settle,
  TEAM,
  UNKNOWN_GITHUB,
} from './key-flows'

/**
 * axe (WCAG 2.1 A and AA plus best practices) on every state of the key flows (E11.S3, NFR-10),
 * in both themes, at desktop and phone size: not only each page at rest, but with its errors
 * showing, its dialogs open and its tables sorted and filtered. The pages at rest are also
 * covered by auth, teams, intake, team-page and console-overview specs.
 */

async function noViolations(page: Page, state: string) {
  await settle(page)
  const { violations } = await scan(page)
  expect(violations, `${state}: ${JSON.stringify(violations, null, 2)}`).toEqual([])
}

/**
 * The contrast between a control's text and its background as the browser paints them: the
 * background (with its transparency and any filter) drawn over its dialog's, both read back
 * as sRGB through a canvas.
 */
async function hoverContrast(control: Locator): Promise<number> {
  return control.evaluate((el) => {
    const ctx = document.createElement('canvas').getContext('2d')
    if (!ctx) throw new Error('no canvas')
    const paint = (colours: string[], filter = 'none') => {
      ctx.reset()
      colours.forEach((colour, i) => {
        ctx.filter = i === colours.length - 1 ? filter : 'none'
        ctx.fillStyle = colour
        ctx.fillRect(0, 0, 1, 1)
      })
      return [...ctx.getImageData(0, 0, 1, 1).data.slice(0, 3)]
    }
    const luminance = (rgb: number[]) => {
      const [r = 0, g = 0, b = 0] = rgb.map((v) => {
        const c = v / 255
        return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
      })
      return 0.2126 * r + 0.7152 * g + 0.0722 * b
    }
    const style = getComputedStyle(el)
    const behind = getComputedStyle(el.closest('[role=dialog]') ?? document.body).backgroundColor
    const background = paint([behind, style.backgroundColor], style.filter)
    const text = paint([style.color])
    const [light, dark] = [luminance(background), luminance(text)].sort((a, b) => b - a)
    return ((light ?? 0) + 0.05) / ((dark ?? 0) + 0.05)
  })
}

for (const theme of THEMES) {
  test.describe(`axe on the key flows, ${theme} theme`, () => {
    test('sign-in: errors, the code step and a new email', async ({ page }) => {
      await preparePage(page, theme, { mockApi: false })
      await mockKeyFlows(page, { signedIn: false })
      await gotoReady(page, '/sign-in', theme)
      await page.getByRole('button', { name: 'Email me a code' }).click()
      await expect(page.getByRole('alert')).toBeVisible()
      await noViolations(page, 'email missing')

      await page.getByRole('textbox', { name: 'Email address' }).fill('maya@example.org')
      await page.getByRole('button', { name: 'Email me a code' }).click()
      // A whole code signs in by itself (here: a wrong one).
      await page.getByRole('textbox', { name: 'Digit 1 of 6' }).fill('000000')
      await expect(page.getByRole('alert')).toBeVisible()
      await noViolations(page, 'wrong code')

      await page.getByRole('button', { name: 'Send a new email' }).click()
      await expect(page.getByText('We sent a new email.')).toBeVisible()
      await noViolations(page, 'new email sent')
    })

    test('join: the invite, a refusal, and the team page after joining', async ({ page }) => {
      await preparePage(page, theme, { mockApi: false })
      const state = await mockKeyFlows(page)
      await gotoReady(page, `/join#token=${INVITE_TOKEN}`, theme)
      await keyPageReady(page, 'Join Lamplight')
      await noViolations(page, 'invite')

      state.joinFull = true
      await page.getByRole('button', { name: 'Join team' }).click()
      await expect(page.getByRole('alert')).toBeVisible()
      await noViolations(page, 'team full')

      state.joinFull = false
      await page.getByRole('button', { name: 'Join team' }).click()
      await keyPageReady(page, 'Lamplight')
      await expect(page.getByText('You’ve joined the team.')).toBeVisible()
      await noViolations(page, 'joined')
    })

    test('join: no invite to open', async ({ page }) => {
      await preparePage(page, theme, { mockApi: false })
      await mockKeyFlows(page)
      await gotoReady(page, '/join', theme)
      await expect(page.getByRole('heading', { name: 'Join a team', level: 1 })).toBeVisible()
      await noViolations(page, 'no invite')
    })

    test('intake: every step with its error showing, a failed save, and the review', async ({
      page,
    }) => {
      await preparePage(page, theme, { mockApi: false })
      const state = await mockKeyFlows(page, { role: 'leader' })
      await gotoReady(page, `/teams/${TEAM}/intake`, theme)
      await keyPageReady(page, 'Your intake for Lamplight')
      const save = page.getByRole('button', { name: 'Continue' })
      const step = (name: string) => page.getByRole('heading', { level: 2, name })

      // About you: both questions unanswered, then a failed save.
      await save.click()
      await expect(page.getByRole('alert').first()).toBeVisible()
      await noViolations(page, 'about you missing')
      await page.getByRole('radio', { name: /I’ve built a little/ }).check()
      await page.getByRole('checkbox').first().check()
      state.failNextSave = true
      await save.click()
      await expect(page.getByText('We couldn’t save this step.')).toBeVisible()
      await noViolations(page, 'save failed')
      await save.click()

      await expect(step('Your laptop')).toBeFocused()
      await save.click()
      await expect(page.getByRole('alert')).toBeVisible()
      await noViolations(page, 'laptop missing')
      await page.getByRole('radio', { name: /Chromebook/ }).check()
      await expect(page.getByTestId('device-flag')).toBeVisible()
      await noViolations(page, 'unsupported laptop')
      await page.getByRole('radio', { name: /Mac with macOS/ }).check()
      await save.click()

      await expect(step('Your GitHub username')).toBeFocused()
      await save.click()
      await expect(page.getByRole('alert')).toBeVisible()
      await noViolations(page, 'username missing')
      await page.getByRole('textbox', { name: /Your GitHub username/ }).fill(UNKNOWN_GITHUB)
      await save.click()
      await expect(page.getByRole('alert')).toContainText('doesn’t exist')
      await page.getByRole('textbox', { name: /Your GitHub username/ }).fill('maya-builds')
      await save.click()

      // The leader's last step: the project summary and anything we should know.
      await expect(step('Your team’s project')).toBeFocused()
      await page
        .getByRole('textbox', { name: 'What does your team plan to build?' })
        .fill('An app for our youth group.')
      const needs = page.getByRole('textbox', { name: /anything we should know/i })
      await needs.fill('x'.repeat(1001))
      await save.click()
      await expect(page.getByRole('alert')).toContainText('1000 characters or fewer')
      await noViolations(page, 'needs too long')
      await needs.fill('Step-free access, please')
      await save.click()

      await expect(step('Check your answers')).toBeFocused()
      await expect(page.getByText(/Your intake is complete. Thank you./)).toBeVisible()
      await noViolations(page, 'review')
      await page.getByRole('button', { name: 'Finish' }).click()
      await expect(step('You’re all set')).toBeFocused()
      await noViolations(page, 'done')
    })

    test('team page: a confirmation dialog open', async ({ page }) => {
      await preparePage(page, theme, { mockApi: false })
      await mockKeyFlows(page, { role: 'leader' })
      await gotoReady(page, `/teams/${TEAM}?tab=team`, theme)
      await keyPageReady(page, 'Lamplight')
      await page.getByRole('button', { name: 'Actions for Daniel Saad' }).click()
      await page.getByRole('menuitem', { name: 'Remove from team' }).click()
      await expect(page.getByRole('dialog')).toBeVisible()
      await noViolations(page, 'remove dialog')
      // The destructive button, hovered, keeps AA contrast (it was reported at 4.2:1 in the
      // dark theme). axe can't judge it (a see-through colour in oklab), so the browser paints
      // it and the contrast is worked out from the pixels.
      const remove = page.getByRole('dialog').getByRole('button', { name: 'Remove', exact: true })
      await remove.hover()
      // Once the hover colour has started changing (next frames) and finished (a transition).
      await page.evaluate(
        () =>
          new Promise((done) => {
            requestAnimationFrame(() => requestAnimationFrame(done))
          }),
      )
      await page.waitForFunction(() =>
        document.getAnimations().every((animation) => animation.playState !== 'running'),
      )
      expect(await hoverContrast(remove)).toBeGreaterThanOrEqual(4.5)
    })

    test('console teams: sorted, filtered to nothing, and a team opened in the drawer', async ({
      page,
    }, testInfo) => {
      const phone = testInfo.project.name === 'phone'
      await preparePage(page, theme, { mockApi: false })
      await mockKeyFlows(page, { role: 'event-manager' })
      await gotoReady(page, '/console/teams', theme)
      await keyPageReady(page, 'Teams')
      if (!phone) {
        const table = page.getByRole('table', { name: 'Teams' })
        await table.getByRole('button', { name: /AI usage/ }).click()
        await expect(table.getByRole('columnheader', { name: /AI usage/ })).toHaveAttribute(
          'aria-sort',
          /ascending|descending/,
        )
        await noViolations(page, 'sorted by AI usage')
      }

      await page.getByRole('searchbox', { name: 'Search teams' }).fill('no such team')
      await expect(
        page.getByRole('heading', { name: 'No team matches these filters' }),
      ).toBeVisible()
      await noViolations(page, 'nothing matches')
      await page.getByRole('button', { name: 'Show every team' }).click()

      await page.getByRole('button', { name: 'Lamplight 01', exact: true }).click()
      await expect(page.getByRole('dialog', { name: 'Lamplight 01' })).toBeVisible()
      await noViolations(page, 'team drawer')
    })
  })
}

// Hover colours inside a dialog (the popover background): the pointer often rests on a dialog's
// button as it opens. Each variant gets the same button, hovered, in both themes. The gallery's
// own buttons are copied into its dialog, so the built CSS is what is checked.
for (const theme of THEMES) {
  test(`dialog buttons, hovered, ${theme} theme: no axe violations`, async ({ page }) => {
    await preparePage(page, theme)
    await gotoReady(page, '/gallery', theme)
    await page.getByRole('button', { name: 'Leave team' }).first().click()
    const dialog = page.getByRole('dialog')
    await expect(dialog).toBeVisible()
    const variants = {
      default: 'Create repository',
      secondary: 'Secondary',
      destructive: 'Remove teammate',
    }
    await page.evaluate((sources) => {
      const footer = document.querySelector('[role=dialog] [data-slot=dialog-footer]')
      if (!footer) throw new Error('no dialog footer')
      for (const [variant, label] of Object.entries(sources)) {
        const source = [...document.querySelectorAll('button')].find(
          (b) => b.textContent.trim() === label,
        )
        if (!source) throw new Error(`no ${variant} button in the gallery`)
        const copy = source.cloneNode(true) as HTMLElement
        copy.dataset.variant = variant
        footer.append(copy)
      }
    }, variants)
    for (const variant of [...Object.keys(variants), 'dialog-destructive']) {
      const button =
        variant === 'dialog-destructive'
          ? dialog.getByRole('button', { name: 'Leave team' })
          : dialog.locator(`[data-variant="${variant}"]`)
      await button.hover()
      const { violations } = await scan(page)
      expect(violations, `${variant} hovered: ${JSON.stringify(violations, null, 2)}`).toEqual([])
    }
  })
}

// WCAG 1.4.10 Reflow: at 320 CSS pixels wide (a 1280px screen zoomed to 400 %), nothing on the
// key pages needs sideways scrolling. Wide tables scroll inside their own box, which is allowed.
test.describe('reflow at 320 pixels', () => {
  for (const { name, path, role, signedIn, heading } of KEY_PAGES) {
    test(`${name}: no sideways scrolling`, async ({ page }, testInfo) => {
      test.skip(testInfo.project.name !== 'desktop', 'sets its own viewport')
      await page.setViewportSize({ width: 320, height: 640 })
      await preparePage(page, 'light', { mockApi: false })
      await mockKeyFlows(page, { role, signedIn })
      await gotoReady(page, path, 'light')
      await keyPageReady(page, heading)
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
      )
      expect(overflow).toBeLessThanOrEqual(0)
    })
  }
})
