import { expect, test, type Page } from '@playwright/test'

import { eventManagerSession, gotoReady, preparePage, scan, THEMES } from './fixtures'

/**
 * People and roles (#48) with the API answered by the test: axe in both themes at desktop and
 * phone size, with the grant dialog open; making an admin and removing an admin role need the
 * address typed, by keyboard alone; focus goes back to the row's menu; event managers are
 * turned away.
 */

const adminSession = {
  ...eventManagerSession,
  user: { ...eventManagerSession.user, roles: ['admin', 'event-manager', 'participant'] },
}

const people = [
  {
    user_id: eventManagerSession.user.id,
    email: eventManagerSession.user.email,
    display_name: eventManagerSession.user.display_name,
    last_sign_in_at: '2030-01-02T10:00:00Z',
    disabled: false,
    invite_unproven: false,
    grants: [{ role: 'admin', event_id: null, event_name: null }],
  },
  {
    user_id: 'u-amal',
    email: 'amal@example.org',
    display_name: 'Amal Khoury',
    last_sign_in_at: '2030-01-03T10:00:00Z',
    disabled: false,
    invite_unproven: false,
    grants: [
      { role: 'admin', event_id: null, event_name: null },
      { role: 'event-manager', event_id: 'ev-1', event_name: 'Build Night Beirut' },
    ],
  },
  {
    user_id: 'u-lina',
    email: 'lina.haddad.with.a.long.address@example.org',
    display_name: 'Lina Haddad',
    last_sign_in_at: null,
    disabled: false,
    invite_unproven: true,
    grants: [],
  },
]

async function answerApi(page: Page) {
  const grants: unknown[] = []
  const revokes: unknown[] = []
  await page.route('**/api/admin/people*', (r) => r.fulfill({ json: { people, truncated: false } }))
  await page.route('**/api/admin/people/grants', (r) => {
    grants.push(r.request().postDataJSON())
    return r.fulfill({
      json: { person: people[1], granted: true, created: false, wiped: false },
    })
  })
  await page.route('**/api/admin/people/*/revoke', (r) => {
    revokes.push(r.request().postDataJSON())
    return r.fulfill({ json: { ...people[1], grants: [] } })
  })
  await page.route('**/api/events', (r) =>
    r.fulfill({ json: [{ id: 'ev-1', name: 'Build Night Beirut' }] }),
  )
  return { grants, revokes }
}

function peopleTable(page: Page) {
  return page.getByRole('table', { name: 'People' }).or(page.getByRole('list', { name: 'People' }))
}

for (const theme of THEMES) {
  test(`People and roles, ${theme} theme: the list and the grant dialog have no axe violations`, async ({
    page,
  }) => {
    await preparePage(page, theme, { session: adminSession })
    await answerApi(page)
    await gotoReady(page, '/admin/people', theme)
    await expect(page.getByRole('heading', { name: 'People and roles', level: 1 })).toBeVisible()
    await expect(peopleTable(page)).toBeVisible()
    await expect(peopleTable(page).getByText('Event manager · Build Night Beirut')).toBeVisible()
    await expect(peopleTable(page).getByText('Address not proven')).toBeVisible()
    expect((await scan(page)).violations).toEqual([])
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    )
    expect(overflow).toBeLessThanOrEqual(0)

    await page.getByRole('button', { name: 'Give someone a role' }).click()
    const dialog = page.getByRole('dialog', { name: 'Give someone a role' })
    await expect(dialog).toBeVisible()
    await dialog.getByLabel('Role').selectOption('admin')
    await dialog.getByLabel(/Email address/).fill('amal@example.org')
    await expect(dialog.getByLabel(/to confirm/)).toBeVisible()
    expect((await scan(page)).violations).toEqual([])
  })
}

test('making an admin by keyboard alone: the address must be typed to confirm', async ({
  page,
}) => {
  await preparePage(page, 'dark', { session: adminSession })
  const { grants } = await answerApi(page)
  await gotoReady(page, '/admin/people', 'dark')
  await page.getByRole('button', { name: 'Give someone a role' }).focus()
  await page.keyboard.press('Enter')
  const dialog = page.getByRole('dialog', { name: 'Give someone a role' })
  await expect(dialog.getByLabel(/Email address/)).toBeFocused()
  await page.keyboard.type('amal@example.org')
  await page.keyboard.press('Tab')
  await expect(dialog.getByLabel('Role')).toBeFocused()
  await dialog.getByLabel('Role').selectOption('admin')
  const give = dialog.getByRole('button', { name: 'Give role' })
  await expect(give).toBeDisabled()
  await dialog.getByLabel(/to confirm/).focus()
  await page.keyboard.type('amal@example.org')
  await expect(give).toBeEnabled()
  await page.keyboard.press('Enter')
  await expect(dialog).toBeHidden()
  expect(grants).toEqual([
    { email: 'amal@example.org', role: 'admin', event_id: null, reclaim: false },
  ])
})

test('removing an admin role needs the address typed; Cancel gives focus back to the row', async ({
  page,
}) => {
  await preparePage(page, 'light', { session: adminSession })
  const { revokes } = await answerApi(page)
  await gotoReady(page, '/admin/people', 'light')
  const menu = page.getByRole('button', { name: 'Actions for Amal Khoury' })
  await menu.focus()
  await page.keyboard.press('Enter')
  await page.getByRole('menuitem', { name: 'Remove FaithTech admin' }).click()
  const confirm = page.getByRole('dialog', { name: 'Remove FaithTech admin from Amal Khoury?' })
  await expect(confirm.getByRole('button', { name: 'Remove role' })).toBeDisabled()
  expect((await scan(page)).violations).toEqual([])
  await confirm.getByRole('button', { name: 'Cancel' }).click()
  await expect(menu).toBeFocused()

  await page.keyboard.press('Enter')
  await page.getByRole('menuitem', { name: 'Remove FaithTech admin' }).click()
  await confirm.getByRole('textbox', { name: /to confirm/ }).fill('amal@example.org')
  await confirm.getByRole('button', { name: 'Remove role' }).click()
  await expect(confirm).toBeHidden()
  expect(revokes).toEqual([{ role: 'admin', event_id: null }])
  // Your own admin role can't be removed here.
  await page
    .getByRole('button', { name: `Actions for ${eventManagerSession.user.display_name}` })
    .click()
  await expect(page.getByRole('menuitem')).toHaveText(['Give a role'])
})

test('event managers are turned away', async ({ page }) => {
  await preparePage(page, 'light')
  await answerApi(page)
  await page.goto('/admin/people')
  await expect(page.getByRole('main')).toBeVisible()
  await expect(page.getByRole('heading', { name: 'People and roles', level: 1 })).toHaveCount(0)
})
