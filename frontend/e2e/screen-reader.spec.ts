import { expect, test, type Page } from '@playwright/test'

import { gotoReady, preparePage } from './fixtures'
import {
  GOOD_CODE,
  announcements,
  INVITE_TOKEN,
  KEY_PAGES,
  keyPageReady,
  mockKeyFlows,
  recordAnnouncements,
  TEAM,
  UNKNOWN_GITHUB,
} from './key-flows'

/**
 * What a screen reader gets on the key flows (E11.S3, NFR-10; WCAG 1.3.1, 2.4.2, 2.4.6, 4.1.2,
 * 4.1.3), read from the browser's accessibility tree: every control has a name, the page has
 * the landmarks and a heading outline without gaps, the tab is titled after the page, and every
 * change of state (an error, a save, a filtered list, a new page) lands in a live region.
 * A real VoiceOver pass is still needed before go-live: see docs/accessibility/audit-E11.S3.md.
 */

/** Visible headings, in page order, as [level, text]. */
async function outline(page: Page): Promise<[number, string][]> {
  return page.evaluate(() =>
    [...document.querySelectorAll<HTMLElement>('h1, h2, h3, h4, h5, h6, [role=heading]')]
      .filter((h) => h.offsetParent !== null && !h.closest('[aria-hidden=true]'))
      .map((h): [number, string] => [
        Number(h.getAttribute('aria-level') ?? h.tagName.slice(1)),
        h.textContent.replace(/\s+/g, ' ').trim(),
      ]),
  )
}

/**
 * Read main the way a screen reader reads the page after a move (an ARIA snapshot): the page's
 * name is its heading, not also an announcement left before it.
 */
async function expectNameOnceInMain(page: Page, name: string) {
  const main = await page.getByRole('main').ariaSnapshot()
  const beforeHeading = main.slice(0, main.indexOf(`heading "${name}" [level=1]`))
  expect(main).toContain(`heading "${name}" [level=1]`)
  expect(beforeHeading, main).not.toContain(name)
  // And once said, the announcement is emptied, so the banner doesn't keep it either.
  await expect(page.getByTestId('route-announcer')).toBeEmpty({ timeout: 4000 })
  expect(await page.getByRole('banner').ariaSnapshot()).not.toContain(name)
}

/**
 * Every control a keyboard or screen-reader user can reach. Radix's hidden form mirror of a
 * checkbox (`aria-hidden`, `tabindex=-1`) is neither, so it doesn't count.
 */
const CONTROLS =
  'a[href], button, input:not([type=hidden]):not([aria-hidden=true][tabindex="-1"]), select, textarea, summary, [tabindex]:not([tabindex="-1"]), [role=button], [role=checkbox], [role=radio], [role=link], [role=tab], [role=switch]'

for (const { name, path, role, signedIn, heading } of KEY_PAGES) {
  test(`${name}: names, landmarks, headings and title`, async ({ page }) => {
    await preparePage(page, 'dark', { mockApi: false })
    await mockKeyFlows(page, { role, signedIn })
    await gotoReady(page, path, 'dark')
    await keyPageReady(page, heading)

    // Landmarks: the site header, its navigation, and one main holding the page's h1. Sign-in
    // has the auth layout: a header with a link home, but no site navigation by design.
    await expect(page.getByRole('banner')).toHaveCount(1)
    await expect(page.getByRole('main')).toHaveCount(1)
    await expect(page.getByRole('main').getByRole('heading', { level: 1 })).toHaveCount(1)
    await expect(page.locator('nav[aria-label="Main"]')).toHaveCount(name === 'sign-in' ? 0 : 1)

    // One h1, and the outline never skips a level on the way down.
    const headings = await outline(page)
    expect(headings.filter(([level]) => level === 1)).toHaveLength(1)
    headings.reduce((previous, [level, text]) => {
      expect(level, `"${text}" skips a heading level`).toBeLessThanOrEqual(previous + 1)
      return level
    }, 0)

    // The tab is named after the page.
    const h1 = await page.getByRole('heading', { level: 1 }).textContent()
    await expect(page).toHaveTitle(h1?.includes('PathCreators') ? h1 : `${h1 ?? ''} · PathCreators`)

    // Every reachable control has an accessible name.
    const controls = page.locator(CONTROLS).filter({ visible: true })
    const count = await controls.count()
    expect(count).toBeGreaterThan(3)
    for (let i = 0; i < count; i++) {
      await expect(controls.nth(i)).toHaveAccessibleName(/\S/)
    }
  })
}

test('sign in, as a screen reader reads it', async ({ page }) => {
  await preparePage(page, 'light', { mockApi: false })
  await mockKeyFlows(page, { role: 'builder', signedIn: false })
  await gotoReady(page, `/sign-in?next=%2Fteams%2F${TEAM}`, 'light')
  await expect(page.getByRole('main')).toMatchAriaSnapshot(`
    - main:
      - heading "Sign in to PathCreators" [level=1]
      - paragraph: Your team's space at FaithTech events.
      - tablist "How to sign in":
        - tab "Email me a link or code" [selected]
        - tab "Password"
      - tabpanel "Email me a link or code":
        - paragraph: /We'll email you a code and a link/
        - textbox "Email address"
        - button "Email me a code"
  `)
  await page.getByRole('button', { name: 'Email me a code' }).click()
  // The error is an alert, and describes the field.
  await expect(page.getByRole('alert')).toHaveText(/Enter your email address, like/)
  await expect(page.getByRole('textbox', { name: 'Email address' })).toHaveAccessibleDescription(
    /Enter your email address, like/,
  )
  await page.getByRole('textbox', { name: 'Email address' }).fill('maya@example.org')
  await page.getByRole('button', { name: 'Email me a code' }).click()
  // One named group of six boxes, each "Digit n of 6", described by the help text.
  await expect(page.getByRole('group', { name: '6-digit code' })).toBeVisible()
  const code = page.getByRole('textbox', { name: 'Digit 1 of 6' })
  await expect(code).toBeFocused()
  await expect(code).toHaveAccessibleDescription(/work once, for 15 minutes/)

  // Signing in (the whole code signs in by itself) goes to the page asked for; its name is
  // announced once.
  await recordAnnouncements(page)
  await code.fill(GOOD_CODE)
  await keyPageReady(page, 'Lamplight')
  await expect.poll(() => announcements(page)).toEqual(['Lamplight'])
  await expect(page.getByTestId('route-announcer')).toHaveAttribute('aria-live', 'polite')
  await expect(page).toHaveTitle('Lamplight · PathCreators')
  await expectNameOnceInMain(page, 'Lamplight')
})

test('join: the invite, a refusal and the welcome are all spoken', async ({ page }) => {
  await preparePage(page, 'light', { mockApi: false })
  const state = await mockKeyFlows(page, { role: 'builder' })
  await gotoReady(page, `/join#token=${INVITE_TOKEN}`, 'light')
  await expect(page.getByRole('main')).toMatchAriaSnapshot(`
    - main:
      - region "Join Lamplight":
        - paragraph: Lina Haddad leads this team for Build Night Beirut.
        - heading "Join Lamplight" [level=1]
        - heading "Build Night Beirut" [level=2]
        - paragraph: /Starts/
        - img "Lina Haddad"
        - paragraph: 1 of 6 places taken.
        - paragraph: /This invite was sent to/
        - button "Join team"
        - button "Not now"
  `)
  state.joinFull = true
  await page.getByRole('button', { name: 'Join team' }).click()
  await expect(page.getByRole('alert')).toContainText('This team is full right now.')
  state.joinFull = false
  // A slow network: the team page shows "Your team page" for 2.5 seconds before the team's
  // name. Only the name is announced, once it is there.
  state.teamDelayMs = 2500
  await recordAnnouncements(page)
  await page.getByRole('button', { name: 'Join team' }).click()
  await expect(page.getByRole('heading', { name: 'Your team page', level: 1 })).toBeVisible()
  await keyPageReady(page, 'Lamplight')
  await expect(
    page.getByRole('status').filter({ hasText: 'You’ve joined the team.' }),
  ).toBeVisible()
  await expect.poll(() => announcements(page), { timeout: 8000 }).toEqual(['Lamplight'])
  await expectNameOnceInMain(page, 'Lamplight')
})

test('intake: each step is a named group, and progress and problems are spoken', async ({
  page,
}) => {
  await preparePage(page, 'dark', { mockApi: false })
  const state = await mockKeyFlows(page, { role: 'builder' })
  await gotoReady(page, `/teams/${TEAM}/intake`, 'dark')
  await keyPageReady(page, 'Your intake for Lamplight')
  await expect(page.getByRole('main')).toMatchAriaSnapshot(`
    - main:
      - link "Back to your team page"
      - heading "Your intake for Lamplight" [level=1]
      - paragraph: About 4 min left
      - list "Intake steps":
        - listitem: /About you\\s*, current step/
        - listitem: /Laptop\\s*, to do/
        - listitem: /GitHub\\s*, to do/
        - listitem: /Anything else\\s*, to do/
        - listitem: /Review\\s*, to do/
      - heading "About you" [level=2]
      - group "How much have you built before?":
        - paragraph: /This helps your team share the work/
        - radio /I’ve never built an app or website/
        - radio /I’ve built a little/
        - radio /I build apps or websites often/
      - group "What would you like to work on?":
        - paragraph: /Pick as many as you like/
        - checkbox "Design"
        - checkbox "Front end"
        - checkbox "Back end"
        - checkbox "Content"
        - checkbox "Something else"
      - button "Continue"
  `)
  // The group says what it is for, and its options describe themselves.
  await expect(
    page.getByRole('radio', { name: /I’ve built a little/ }),
  ).toHaveAccessibleDescription(/Maybe a website/)

  // A choice missing: an alert inside the group.
  await page.getByRole('button', { name: 'Continue' }).click()
  await expect(
    page.getByRole('group', { name: /How much have you built/ }).getByRole('alert'),
  ).toHaveText(/Pick the one that fits you best/)

  // A save that fails: an alert, and the answers stay.
  await page.getByRole('radio', { name: /I’ve built a little/ }).check()
  await page.getByRole('checkbox').first().check()
  state.failNextSave = true
  await page.getByRole('button', { name: 'Continue' }).click()
  await expect(page.getByRole('alert')).toContainText('We couldn’t save this step.')
  await expect(page.getByRole('checkbox').first()).toBeChecked()

  // A step saved: focus and the reading position move to the next step's heading, and the
  // stepper says where you are.
  await page.getByRole('button', { name: 'Continue' }).click()
  await expect(page.getByRole('heading', { level: 2, name: 'Your laptop' })).toBeFocused()
  await expect(
    page.getByRole('list', { name: 'Intake steps' }).locator('[aria-current="step"]'),
  ).toHaveText(/Laptop\s*, current step/)

  // GitHub: an unknown name is an alert tied to the field; a known one is a status.
  await page.goto(`/teams/${TEAM}/intake?step=github`)
  const username = page.getByRole('textbox', { name: /Your GitHub username/ })
  await username.fill(UNKNOWN_GITHUB)
  await page.getByRole('button', { name: 'Continue' }).click()
  await expect(page.getByRole('alert')).toHaveText(/That GitHub username doesn’t exist/)
  await expect(username).toHaveAccessibleDescription(/That GitHub username doesn’t exist/)
  await expect(username).toHaveAttribute('aria-invalid', 'true')
  await expect(
    page.getByRole('link', { name: 'Create a free GitHub account (opens in a new tab)' }),
  ).toBeVisible()
})

test('team page: sections are named regions, the next step moves the reading position', async ({
  page,
}) => {
  await preparePage(page, 'dark', { mockApi: false })
  await mockKeyFlows(page, { role: 'participant' })
  await gotoReady(page, `/teams/${TEAM}`, 'dark')
  await keyPageReady(page, 'Lamplight')
  // The page is in named tabs; each section is a region named by its heading.
  await expect(page.getByRole('tablist', { name: 'Team page' })).toBeVisible()
  const regions = page.getByRole('tabpanel').getByRole('region')
  expect(await regions.count()).toBeGreaterThanOrEqual(3)
  await expect(page.getByRole('region', { name: 'Your next step' })).toBeVisible()
  await expect(page.getByRole('region', { name: 'Your checklist' })).toBeVisible()
  // The checklist says each item's state in words, not only with an icon.
  await expect(page.getByRole('list', { name: 'Your checklist' })).toContainText(/To do|Done/)
  // A checklist item moves the reading position: its tab opens, focus lands on its heading.
  await page
    .getByRole('list', { name: 'Your checklist' })
    .getByRole('link', { name: 'Start your intake' })
    .click()
  await expect(page.getByRole('tab', { name: 'Team', selected: true })).toBeVisible()
  await expect(page.getByRole('region', { name: 'Intake and project' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Intake and project', level: 2 })).toBeFocused()
  // The next step itself opens the intake (#11).
  await page.getByRole('tab', { name: 'Overview' }).click()
  await page.getByTestId('next-step').getByRole('link', { name: 'Start your intake' }).click()
  await expect(page).toHaveURL(new RegExp(`/teams/${TEAM}/intake$`))
})

test('console teams: the table is navigable and its changes are spoken', async ({
  page,
}, testInfo) => {
  test.skip(testInfo.project.name === 'phone', 'phones get cards, checked in a11y-flows')
  await preparePage(page, 'light', { mockApi: false })
  await mockKeyFlows(page, { role: 'event-manager' })
  await gotoReady(page, '/console/teams', 'light')
  await keyPageReady(page, 'Teams')
  const table = page.getByRole('table', { name: 'Teams' })
  // Column headers name the columns; each row is headed by its team.
  await expect(table.getByRole('columnheader', { name: /Needs attention/ })).toHaveAttribute(
    'aria-sort',
    'descending',
  )
  await expect(table.getByRole('rowheader')).toHaveCount(6)
  // Every reason a team needs attention is read out, even past the two chips shown.
  await expect(table.getByRole('list', { name: 'Why Lamplight 01 needs attention' })).toBeVisible()

  // Filtering updates a status line; sorting updates aria-sort.
  const status = page.getByRole('status').filter({ hasText: /^Showing/ })
  await expect(status).toHaveText('Showing 6 of 6 teams.')
  await page.getByRole('radio', { name: /^Needs attention/ }).click()
  await expect(status).toHaveText('Showing 2 of 6 teams.')
  await table.getByRole('button', { name: /AI usage/ }).click()
  await expect(table.getByRole('columnheader', { name: /AI usage/ })).toHaveAttribute(
    'aria-sort',
    /ascending|descending/,
  )
})
