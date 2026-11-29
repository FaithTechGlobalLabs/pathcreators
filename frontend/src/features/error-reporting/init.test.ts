import { afterEach, describe, expect, it, vi } from 'vitest'

import { CLIENT_CONFIG_URL, initErrorReporting, resetErrorReportingForTests } from './init'

function respond(body: unknown, status = 200): typeof fetch {
  return vi.fn(() => Promise.resolve(new Response(JSON.stringify(body), { status })))
}

afterEach(() => {
  resetErrorReportingForTests()
})

describe('initErrorReporting', () => {
  it('stays off and never loads the SDK when the API says so', async () => {
    const loadSentry = vi.fn()
    const fetchFn = respond({ sentry: { enabled: false } })
    await expect(initErrorReporting({ fetchFn, loadSentry })).resolves.toBe(false)
    expect(fetchFn).toHaveBeenCalledWith(CLIENT_CONFIG_URL, expect.anything())
    expect(loadSentry).not.toHaveBeenCalled()
  })

  it('starts Sentry through the same-origin tunnel when on', async () => {
    const init = vi.fn()
    const fetchFn = respond({
      sentry: {
        enabled: true,
        dsn: 'https://browser@sentry.invalid/0',
        tunnel: '/api/observability/sentry-tunnel',
        environment: 'staging',
        release: 'abc123',
      },
    })
    await expect(
      initErrorReporting({ fetchFn, loadSentry: () => Promise.resolve({ init }) }),
    ).resolves.toBe(true)
    expect(init).toHaveBeenCalledWith(
      expect.objectContaining({
        tunnel: '/api/observability/sentry-tunnel',
        environment: 'staging',
        release: 'abc123',
        dataCollection: { userInfo: false, cookies: false, httpBodies: [] },
        tracesSampleRate: 0,
      }),
    )
  })

  it('starts only once', async () => {
    const fetchFn = respond({ sentry: { enabled: false } })
    await initErrorReporting({ fetchFn })
    await initErrorReporting({ fetchFn })
    expect(fetchFn).toHaveBeenCalledTimes(1)
  })

  it('treats an API error or network failure as off', async () => {
    await expect(initErrorReporting({ fetchFn: respond({}, 500) })).resolves.toBe(false)
    resetErrorReportingForTests()
    const failing = vi.fn(() => Promise.reject(new TypeError('offline')))
    await expect(initErrorReporting({ fetchFn: failing })).resolves.toBe(false)
  })

  it('a real browser envelope goes to the tunnel, not to Sentry', async () => {
    const sent: { url: string; body: string }[] = []
    const fetchFn = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = input instanceof Request ? input.url : String(input)
      if (url.endsWith(CLIENT_CONFIG_URL)) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              sentry: {
                enabled: true,
                dsn: 'https://browser@sentry.invalid/0',
                tunnel: '/api/observability/sentry-tunnel',
                environment: 'test',
              },
            }),
          ),
        )
      }
      sent.push({ url, body: typeof init?.body === 'string' ? init.body : '' })
      return Promise.resolve(new Response('{}'))
    })
    vi.stubGlobal('fetch', fetchFn)
    try {
      await expect(initErrorReporting({ fetchFn })).resolves.toBe(true)
      const Sentry = await import('@sentry/browser')
      Sentry.captureException(new Error('frontend boom'))
      await Sentry.flush(2000)
      const envelope = sent.find((s) => s.url.endsWith('/api/observability/sentry-tunnel'))
      expect(envelope?.body).toContain('frontend boom')
      expect(sent.some((s) => s.url.includes('sentry.invalid'))).toBe(false)
      await Sentry.close()
    } finally {
      vi.unstubAllGlobals()
    }
  })
})
