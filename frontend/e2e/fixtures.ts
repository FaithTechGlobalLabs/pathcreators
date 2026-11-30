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

/** A signed-in event manager, so role-gated pages (the console) render without an API. */
export const eventManagerSession = {
  authenticated: true,
  user: {
    id: 'e2e-user',
    email: 'sam@example.org',
    display_name: 'Sam Event',
    roles: ['event-manager', 'participant'],
    event_roles: [],
  },
  csrf_token: 'e2e-csrf',
  dev_login: false,
}

export const signedOutSession = {
  authenticated: false,
  user: null,
  csrf_token: 'e2e-csrf',
  dev_login: false,
}

/**
 * Answer /api/health and /api/auth/session so the shell renders without an API, and save the
 * theme to start in. The session defaults to a signed-in event manager.
 */
export async function preparePage(
  page: Page,
  theme: Theme,
  { mockApi = true, session = eventManagerSession }: { mockApi?: boolean; session?: object } = {},
) {
  if (mockApi) {
    await page.route('**/api/health', (route) => route.fulfill({ json: healthy }))
    await page.route('**/api/auth/session', (route) => route.fulfill({ json: session }))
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

/**
 * Run axe once the page is still: a dialog fading in (or a colour easing to its hover shade)
 * is part-transparent for a moment, and axe would judge that frame's colours, which nobody
 * reads. Endless animations (a spinner) don't count, and nor do scroll-driven ones, which
 * stand wherever the scroll left them.
 */
export async function scan(page: Page) {
  await page
    .waitForFunction(
      () =>
        document.getAnimations().every(
          (animation) =>
            animation.playState !== 'running' ||
            animation.effect?.getTiming().iterations === Infinity ||
            // Scroll-driven (a ScrollTimeline or ViewTimeline): it follows the scroll
            // position, not the clock, so it reads "running" for as long as the page is open.
            !(animation.timeline instanceof DocumentTimeline),
        ),
      undefined,
      { timeout: 5000 },
    )
    .catch(() => undefined)
  const results = await new AxeBuilder({ page }).withTags(AXE_TAGS).analyze()
  return results
}
