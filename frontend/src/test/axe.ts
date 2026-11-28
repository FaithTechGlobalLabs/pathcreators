import { configureAxe } from 'vitest-axe'

/**
 * axe-core for component tests (jsdom). Two rules are off here and covered elsewhere:
 * - color-contrast: jsdom does not paint, so axe cannot measure it. The Playwright suite
 *   (e2e/a11y.spec.ts) runs it in Chromium, and build_tokens.py checks every token pair.
 * - region: a component on its own is not inside a page landmark. The shell test keeps it on.
 */
export const axe = configureAxe({
  rules: {
    'color-contrast': { enabled: false },
    region: { enabled: false },
  },
})

/** axe with every rule jsdom can run, for whole pages rendered inside the shell. */
export const axePage = configureAxe({ rules: { 'color-contrast': { enabled: false } } })
