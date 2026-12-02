import { expect, type Page, type TestInfo } from '@playwright/test'

/**
 * The signed-in shell from a test's point of view (the left sidebar on desktop; on phones a top
 * bar whose menu button opens the same navigation in a sheet). Specs that click through the
 * navigation or the account menu use these, so they work on both projects.
 */

export function isPhone(testInfo: TestInfo): boolean {
  return testInfo.project.name === 'phone'
}

/** The main navigation (on phones, opens the menu sheet first). */
export async function openNav(page: Page, testInfo: TestInfo) {
  if (isPhone(testInfo)) {
    await page.getByRole('button', { name: 'Open menu' }).click()
    await expect(page.getByRole('dialog', { name: 'Menu' })).toBeVisible()
  }
  const nav = page.getByRole('navigation', { name: 'Main' })
  await expect(nav).toBeVisible()
  return nav
}

/** The account block's button: the person's name and role ("Maya Cohen, Team leader"). */
export function accountButton(page: Page, name: string) {
  return page.getByRole('button', { name: new RegExp(name) })
}

/** Open the account menu (Account, Theme, Sign out). */
export async function openAccountMenu(page: Page, testInfo: TestInfo, name: string) {
  if (isPhone(testInfo)) await openNav(page, testInfo)
  await accountButton(page, name).click()
  const menu = page.getByRole('menu')
  await expect(menu).toBeVisible()
  return menu
}

export async function signOut(page: Page, testInfo: TestInfo, name: string) {
  const menu = await openAccountMenu(page, testInfo, name)
  await menu.getByRole('menuitem', { name: 'Sign out' }).click()
}
