import AxeBuilder from '@axe-core/playwright'
import { expect, type Page } from '@playwright/test'

export type Theme = 'dark' | 'light'
export const THEMES: readonly Theme[] = ['dark', 'light']
export const THEME_STORAGE_KEY = 'pathcreators-theme'

/** WCAG 2.1 A and AA, plus axe's best practices (NFR-10). */
export const AXE_TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'best-practice']

export const healthy = {
  status: 'healthy',
  version: '0.1.0',
  environment: 'local',
  database: { status: 'connected', schema_revision: 'e2e', latency_ms: 1 },
}

/** Answer /api/health so the shell renders without an API, and save the theme to start in. */
export async function preparePage(page: Page, theme: Theme, { mockApi = true } = {}) {
  if (mockApi) {
    await page.route('**/api/health', (route) => route.fulfill({ json: healthy }))
  }
  await page.addInitScript(
    ([key, value]) => {
      // Only on the first load, so a test can change the theme and reload.
      if (!sessionStorage.getItem('e2e-theme-set')) {
        localStorage.setItem(key, value)
        sessionStorage.setItem('e2e-theme-set', '1')
      }
    },
    [THEME_STORAGE_KEY, theme] as const,
  )
}

export async function gotoReady(page: Page, path: string, theme: Theme) {
  await page.goto(path)
  await expect(page.locator('html')).toHaveClass(new RegExp(`\\b${theme}\\b`))
  await expect(page.getByRole('main')).toBeVisible()
  // Wait until fonts are in, so contrast and screenshots see the real text.
  await page.evaluate(() => document.fonts.ready.then(() => undefined))
}

export async function scan(page: Page) {
  const results = await new AxeBuilder({ page }).withTags(AXE_TAGS).analyze()
  return results
}
