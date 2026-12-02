import { expect, test, type Locator, type Page } from '@playwright/test'

import { gotoReady, preparePage, THEMES } from './fixtures'
import {
  describedBy,
  expectVisibleFocus,
  focused,
  GOOD_CODE,
  announcements,
  INVITE_TOKEN,
  KEY_PAGES,
  keyPageReady,
  mockKeyFlows,
  recordAnnouncements,
  settle,
  tabTo,
  type Stop,
  TEAM,
  UNKNOWN_GITHUB,
} from './key-flows'

/**
 * Keyboard only (E11.S3, NFR-10, WCAG 2.1.1, 2.1.2, 2.4.1, 2.4.3, 2.4.7, 3.3.1): sign in, join a
 * team and fill the whole intake with Tab, Shift+Tab, Enter, Space and the arrow keys. Every Tab
 * stop must show the focus ring on screen; focus goes where the person needs it next (the code
 * field, the next step's heading, the page after a link), into dialogs and back out of them;
 * nothing traps it; and errors are tied to their field and announced.
 * Runs at desktop and phone size (a phone with a keyboard: switch access, a Bluetooth keyboard).
 */

/**
 * The controls appear on screen in this order (reading order: top to bottom, then left to
 * right on the same line), the same order Tab visits them.
 */
async function expectReadingOrder(controls: Locator[]) {
  const boxes = await Promise.all(controls.map((c) => c.boundingBox()))
  for (let i = 1; i < boxes.length; i++) {
    const before = boxes[i - 1]
    const after = boxes[i]
    if (!before || !after) throw new Error('control not on screen')
    const sameLine = Math.abs(before.y - after.y) < before.height / 2
    expect(
      sameLine ? after.x > before.x : after.y > before.y,
      `control ${String(i + 1)} should come after control ${String(i)} on screen`,
    ).toBe(true)
  }
}

/** Type into the focused field, as a keyboard does (select what's there first). */
async function typeHere(page: Page, text: string) {
  await page.keyboard.press('ControlOrMeta+a')
  await page.keyboard.type(text)
}

test.describe('keyboard only', () => {
  test('sign in: email, a wrong code, the right code, then the page you asked for', async ({
    page,
  }) => {
    await preparePage(page, 'dark', { mockApi: false })
    const state = await mockKeyFlows(page, { role: 'builder', signedIn: false })
    await gotoReady(page, `/sign-in?next=%2Fteams%2F${TEAM}`, 'dark')
    await keyPageReady(page, 'Sign in to PathCreators')

    const email = page.getByRole('textbox', { name: 'Email address' })
    const stops = await tabTo(page, email)
    // The skip link first, then the header, then the form: the order things appear in.
    expect(stops[0]?.name).toBe('Skip to main content')
    expect(stops.at(-1)?.name).toBe('Email address')

    // Nothing typed: the error is tied to the field and spoken.
    await page.keyboard.press('Enter')
    await expect(email).toBeFocused()
    await expect(email).toHaveAttribute('aria-invalid', 'true')
    expect(await describedBy(email)).toContain('Enter your email address')
    await expect(page.getByRole('alert')).toHaveText(/Enter your email address/)

    await typeHere(page, 'maya@example.org')
    await page.keyboard.press('Enter')
    await expect(page.getByRole('heading', { name: 'Check your email', level: 1 })).toBeVisible()
    // Six boxes: focus starts in the first.
    const code = page.getByRole('textbox', { name: 'Digit 1 of 6' })
    await expect(code).toBeFocused()

    // Asking for a new email fails: the reason is spoken and focus stays on the button.
    state.failSignIn = true
    const resend = page.getByRole('button', { name: 'Send a new email' })
    await tabTo(page, resend)
    await page.keyboard.press('Enter')
    await expect(page.getByRole('alert')).toHaveText(/Sign-in is busy right now/)
    await expect(resend).toBeFocused()
    state.failSignIn = false
    await tabTo(page, code, { backwards: true })

    // Typing moves on box by box; the sixth digit signs in by itself.
    await page.keyboard.type('000000')
    await expect(code).toHaveAttribute('aria-invalid', 'true')
    await expect(code).toBeFocused()
    expect(await describedBy(code)).toMatch(/That code didn.t work/)
    await expect(page.getByRole('alert')).toHaveText(/That code didn.t work/)

    await recordAnnouncements(page)
    // Backspace empties the boxes from the last one back.
    await page.keyboard.press('End')
    for (let i = 0; i < 6; i++) await page.keyboard.press('Backspace')
    await expect(code).toHaveValue('')
    await page.keyboard.type(GOOD_CODE)
    await expect(page).toHaveURL(new RegExp(`/teams/${TEAM}$`))
    await keyPageReady(page, 'Lamplight')
    // The new page takes focus (not lost on <body>), and its name is announced once.
    await expect(page.getByRole('main')).toBeFocused()
    await expect.poll(() => announcements(page)).toEqual(['Lamplight'])
  })

  test('join a team from an invite', async ({ page }) => {
    await preparePage(page, 'light', { mockApi: false })
    const state = await mockKeyFlows(page, { role: 'builder' })
    await gotoReady(page, `/join#token=${INVITE_TOKEN}`, 'light')
    await keyPageReady(page, 'Join Lamplight')

    // A full team: the reason is announced, and focus stays on the button (busy while it
    // works, not disabled), so Enter tries again from the same place.
    state.joinFull = true
    const join = page.getByRole('button', { name: 'Join team' })
    await tabTo(page, join)
    await page.keyboard.press('Enter')
    await expect(page.getByRole('alert')).toContainText('This team is full right now.')
    await expect(join).toBeFocused()

    state.joinFull = false
    await page.keyboard.press('Enter')
    await expect(page).toHaveURL(new RegExp(`/teams/${TEAM}$`))
    await keyPageReady(page, 'Lamplight')
    await expect(page.getByRole('main')).toBeFocused()
    await expect(
      page.getByRole('status').filter({ hasText: 'You’ve joined the team.' }),
    ).toBeVisible()
  })

  for (const role of ['leader', 'builder'] as const) {
    test(`the whole intake, every step, by keyboard (${role})`, async ({ page }, testInfo) => {
      const leader = role === 'leader'
      await preparePage(page, 'dark', { mockApi: false })
      const state = await mockKeyFlows(page, { role })
      await gotoReady(page, `/teams/${TEAM}/intake`, 'dark')
      await keyPageReady(page, 'Your intake for Lamplight')
      const step = (name: string) => page.getByRole('heading', { level: 2, name })
      const save = page.getByRole('button', { name: 'Continue' })
      const steps = page.getByRole('list', { name: 'Intake steps' })

      // 1. About you: a radio group and checkboxes. Tab in, arrows choose, Space ticks.
      await expect(step('About you')).toBeVisible()
      await expect(steps.locator('[aria-current="step"]')).toContainText('About you')
      // Continuing with nothing chosen: each question's error is announced, and focus goes
      // to the first one.
      await tabTo(page, save)
      await page.keyboard.press('Enter')
      await expect(page.getByRole('alert').first()).toContainText('Pick the one that fits you best')
      await expect(page.getByRole('radio', { name: /I’ve never built/ })).toBeFocused()
      // The radio group is one Tab stop; the arrow keys move and choose inside it.
      await page.keyboard.press('ArrowDown')
      await expect(page.getByRole('radio', { name: /I’ve built a little/ })).toBeChecked()
      const firstRole = page.getByRole('checkbox').first()
      await tabTo(page, firstRole)
      await page.keyboard.press('Space')
      await page.keyboard.press('Tab')
      await page.keyboard.press('Space')
      await expect(page.getByRole('checkbox', { checked: true })).toHaveCount(2)
      await tabTo(page, save)
      await page.keyboard.press('Enter')

      // 2. Laptop: one radio group in a compact list.
      await expect(step('Your laptop')).toBeFocused()
      await tabTo(page, page.getByRole('radio').first())
      await page.keyboard.press('Space')
      await expect(page.getByRole('radio', { name: /Mac with macOS/ })).toBeChecked()
      await tabTo(page, save)
      await page.keyboard.press('Enter')

      // 3. GitHub: a name GitHub doesn't know is explained next to the field, and announced.
      await expect(step('Your GitHub username')).toBeFocused()
      const username = page.getByRole('textbox', { name: /Your GitHub username/ })
      await tabTo(page, username)
      await page.keyboard.type(UNKNOWN_GITHUB)
      await page.keyboard.press('Enter')
      await expect(username).toHaveAttribute('aria-invalid', 'true')
      await expect(username).toBeFocused()
      expect(await describedBy(username)).toContain('That GitHub username doesn’t exist')
      await expect(page.getByRole('alert')).toHaveText(/That GitHub username doesn’t exist/)
      await typeHere(page, 'maya-builds')
      await page.keyboard.press('Enter')

      // 4. The last questions (with the project summary for the leader). A failed save is
      // announced and keeps focus on the button.
      await expect(step(leader ? 'Your team’s project' : 'Anything we should know')).toBeFocused()
      if (leader) {
        await tabTo(page, page.getByRole('textbox', { name: 'What does your team plan to build?' }))
        await page.keyboard.type('An app where our youth group shares prayer requests.')
      }
      await tabTo(page, page.getByRole('textbox', { name: /anything we should know/i }))
      await page.keyboard.type('Step-free access, please')
      state.failNextSave = true
      await tabTo(page, save)
      await page.keyboard.press('Enter')
      await expect(page.getByRole('alert')).toContainText('We couldn’t save this step.')
      await expect(save).toBeFocused()
      await page.keyboard.press('Enter')

      // 5. Review: every answer, one "Edit" per step, then Finish.
      await expect(step('Check your answers')).toBeFocused()
      await expect(
        page.getByRole('status').filter({ hasText: 'Your intake is complete' }),
      ).toBeVisible()
      await expect(page.getByText('maya-builds', { exact: true })).toBeVisible()
      const edit = page.getByRole('button', { name: 'Edit: Your laptop' })
      await tabTo(page, edit)
      await page.keyboard.press('Enter')
      await expect(step('Your laptop')).toBeFocused()
      await tabTo(page, save)
      await page.keyboard.press('Enter')
      await expect(step('Your GitHub username')).toBeFocused()
      if (testInfo.project.name === 'desktop') {
        // The stepper (above the step, so Shift+Tab) takes you straight back to the review.
        await tabTo(page, steps.getByRole('button', { name: /Review/ }), { backwards: true })
        await page.keyboard.press('Enter')
      } else {
        // Phones have a compact stepper without buttons: Continue to the review.
        await tabTo(page, save)
        await page.keyboard.press('Enter')
        await expect(step(leader ? 'Your team’s project' : 'Anything we should know')).toBeFocused()
        await tabTo(page, save)
        await page.keyboard.press('Enter')
      }
      await expect(step('Check your answers')).toBeFocused()
      await tabTo(page, page.getByRole('button', { name: 'Finish' }))
      await page.keyboard.press('Enter')
      await expect(step('You’re all set')).toBeFocused()
      // Shift+Tab never gets stuck: back to the skip link at the top.
      await tabTo(page, page.getByRole('link', { name: 'Skip to main content' }), {
        backwards: true,
      })

      expect(state.saved).toEqual([
        { skill_level: 'some_experience', roles: expect.any(Array) as unknown },
        { device_os: 'macos-13-plus' },
        { github_username: UNKNOWN_GITHUB },
        { github_username: 'maya-builds' },
        ...(leader ? [{ summary: 'An app where our youth group shares prayer requests.' }] : []),
        { needs: 'Step-free access, please' },
        { needs: 'Step-free access, please' },
      ])
    })
  }

  test('a dialog takes focus, keeps it, and gives it back', async ({ page }) => {
    await preparePage(page, 'dark', { mockApi: false })
    await mockKeyFlows(page, { role: 'leader' })
    await gotoReady(page, `/teams/${TEAM}?tab=team`, 'dark')
    await keyPageReady(page, 'Lamplight')
    // The row's "…" menu, by keyboard: Enter opens it, arrows pick "Remove from team".
    const remove = page.getByRole('button', { name: 'Actions for Daniel Saad' })
    await tabTo(page, remove, { max: 120 })
    await page.keyboard.press('Enter')
    const item = page.getByRole('menuitem', { name: 'Remove from team' })
    await expect(item).toBeVisible()
    for (let i = 0; i < 5 && !(await item.evaluate((el) => el === document.activeElement)); i++) {
      await page.keyboard.press('ArrowDown')
    }
    await expect(item).toBeFocused()
    await page.keyboard.press('Enter')
    const dialog = page.getByRole('dialog', { name: 'Remove Daniel Saad from the team?' })
    await expect(dialog).toBeVisible()
    expect(await dialog.evaluate((d) => d.contains(document.activeElement))).toBe(true)
    // Tab cycles inside the open dialog (it is modal), with a visible ring on each stop.
    for (let i = 0; i < 6; i++) {
      await page.keyboard.press('Tab')
      expect(await dialog.evaluate((d) => d.contains(document.activeElement))).toBe(true)
      await expectVisibleFocus(page, await focused(page))
    }
    // Its buttons are in Tab order on screen too: Cancel, then Remove (side by side on a
    // desktop, stacked on a phone).
    await expect(dialog.getByRole('button', { name: 'Cancel' })).toBeVisible()
    await settle(page)
    await expectReadingOrder([
      dialog.getByRole('button', { name: 'Cancel' }),
      dialog.getByRole('button', { name: 'Remove', exact: true }),
    ])
    // Removing fails (the mock refuses): the reason is spoken inside the dialog and focus
    // stays on the button that was pressed.
    const confirm = dialog.getByRole('button', { name: 'Remove', exact: true })
    await tabTo(page, confirm)
    await page.keyboard.press('Enter')
    await expect(dialog.getByRole('alert')).toBeVisible()
    await expect(confirm).toBeFocused()
    await page.keyboard.press('Escape')
    await expect(dialog).toBeHidden()
    await expect(remove).toBeFocused()
  })

  test('a signed-out link to the intake opens sign-in with the skip link first', async ({
    page,
  }) => {
    await preparePage(page, 'light', { mockApi: false })
    await mockKeyFlows(page, { role: 'builder', signedIn: false })
    await page.goto(`/teams/${TEAM}/intake`)
    await expect(page).toHaveURL(/\/sign-in\?next=/)
    await keyPageReady(page, 'Sign in to PathCreators')
    await recordAnnouncements(page)
    // The redirect is part of opening the page: nothing moved focus or spoke (give an
    // announcement time to come, as it would after a real move).
    await page.waitForTimeout(1000)
    expect((await focused(page)).tag).toBe('body')
    await page.keyboard.press('Tab')
    await expect(page.getByRole('link', { name: 'Skip to main content' })).toBeFocused()
    expect(await announcements(page)).toEqual([])
  })

  test('form buttons on screen in the order Tab takes them', async ({ page }) => {
    await preparePage(page, 'light', { mockApi: false })
    await mockKeyFlows(page, { role: 'builder' })
    await gotoReady(page, `/teams/${TEAM}/intake?step=needs`, 'light')
    await keyPageReady(page, 'Your intake for Lamplight')
    const back = page.getByRole('button', { name: 'Back' })
    const save = page.getByRole('button', { name: 'Continue' })
    await expectReadingOrder([back, save])
    await back.focus()
    await page.keyboard.press('Tab')
    await expect(save).toBeFocused()
  })

  test('phone: the menu opens as a sheet, keeps focus inside, and Escape returns to its button', async ({
    page,
  }, testInfo) => {
    test.skip(testInfo.project.name !== 'phone', 'the menu button only exists on phones')
    await preparePage(page, 'dark', { mockApi: false })
    await mockKeyFlows(page, { role: 'builder' })
    await gotoReady(page, `/teams/${TEAM}`, 'dark')
    await keyPageReady(page, 'Lamplight')
    // By position, not role: while the sheet is open the page behind it is hidden from the
    // accessibility tree, the button included.
    const menu = page.locator('[data-slot="top-bar"] button[aria-expanded]')
    await expect(menu).toHaveAccessibleName('Open menu')
    await tabTo(page, menu)
    await page.keyboard.press('Enter')
    await expect(menu).toHaveAttribute('aria-expanded', 'true')
    const sheet = page.getByRole('dialog', { name: 'Menu' })
    await expect(sheet).toBeVisible()
    // Focus is in the sheet, and Tab keeps it there (a modal: the page behind is inert).
    for (let i = 0; i < 12; i++) {
      expect(await sheet.evaluate((n) => n.contains(document.activeElement))).toBe(true)
      await page.keyboard.press('Tab')
    }
    const nav = sheet.getByRole('navigation', { name: 'Main' })
    await expect(nav).toBeVisible()
    // Escape closes it and returns to the button.
    await page.keyboard.press('Escape')
    await expect(sheet).toBeHidden()
    await expect(menu).toBeFocused()
  })

  test('desktop: the account menu opens from the keyboard and Escape returns to it', async ({
    page,
  }, testInfo) => {
    test.skip(testInfo.project.name !== 'desktop', 'the sidebar account block is on desktops')
    await preparePage(page, 'dark', { mockApi: false })
    await mockKeyFlows(page, { role: 'builder' })
    await gotoReady(page, `/teams/${TEAM}`, 'dark')
    await keyPageReady(page, 'Lamplight')
    const account = page.locator('[data-slot="sidebar"] button[aria-haspopup="menu"]')
    await tabTo(page, account)
    await page.keyboard.press('Enter')
    const menu = page.getByRole('menu')
    await expect(menu).toBeVisible()
    await page.keyboard.press('ArrowDown')
    expect(await menu.evaluate((n) => n.contains(document.activeElement))).toBe(true)
    await page.keyboard.press('Escape')
    await expect(menu).toBeHidden()
    await expect(account).toBeFocused()
  })

  for (const theme of THEMES)
    for (const { name, path, role, signedIn, heading } of KEY_PAGES) {
      test(`${name}, ${theme} theme: skip link, every stop visible, no trap`, async ({ page }) => {
        await preparePage(page, theme, { mockApi: false })
        await mockKeyFlows(page, { role, signedIn })
        await gotoReady(page, path, theme)
        await keyPageReady(page, heading)

        // Tab through the whole page from the top: each stop shows its ring on screen, and focus
        // leaves the page at the end instead of getting stuck. A date-and-time field takes a
        // press per part, so "stuck" means the same element for more presses than any needs.
        const seen: Stop[] = []
        let repeats = 0
        for (let i = 0; ; i++) {
          await page.keyboard.press('Tab')
          const stop = await focused(page)
          if (stop.tag === 'body') break
          await expectVisibleFocus(page, stop)
          expect(stop.inViewport, `focused but off screen: ${stop.label}`).toBe(true)
          repeats = seen.at(-1)?.id === stop.id ? repeats + 1 : 0
          expect(repeats, `focus is stuck on ${stop.label}`).toBeLessThan(8)
          seen.push(stop)
          expect(i, 'the tab order never ends').toBeLessThan(500)
        }
        expect(seen[0]?.name).toBe('Skip to main content')
        expect(new Set(seen.map((s) => s.id)).size).toBeGreaterThan(4)

        // The skip link is the first stop, and lands in the page's own content.
        await page.reload()
        await keyPageReady(page, heading)
        await page.keyboard.press('Tab')
        const skip = page.getByRole('link', { name: 'Skip to main content' })
        await expect(skip).toBeFocused()
        await expect(skip).toBeInViewport()
        await page.keyboard.press('Enter')
        await expect(page.getByRole('main')).toBeFocused()
        await page.keyboard.press('Tab')
        expect(
          await page.getByRole('main').evaluate((m) => m.contains(document.activeElement)),
          'the first Tab after the skip link stays in the main content',
        ).toBe(true)
      })
    }
})
