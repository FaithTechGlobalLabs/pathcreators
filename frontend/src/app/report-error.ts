/** Errors already handed to error reporting, so a re-render doesn't report one twice. */
const reported = new WeakSet<object>()

/**
 * Hand a caught error to the browser's error reporting, as if nobody had caught it: React Router
 * catches render errors, so they would otherwise never reach `window.onerror`, where error
 * reporting (Sentry, `features/error-reporting`, when it is on) listens.
 */
export function reportCaughtError(error: unknown) {
  if (typeof error !== 'object' || error === null || reported.has(error)) return
  reported.add(error)
  if (typeof window.reportError === 'function') {
    window.reportError(error)
    return
  }
  const message = error instanceof Error ? error.message : 'Page error'
  window.dispatchEvent(new ErrorEvent('error', { error, message }))
}
