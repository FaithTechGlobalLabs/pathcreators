import { describe, expect, it } from 'vitest'

import { scrubBreadcrumb, scrubEvent, scrubText, scrubUrl } from './scrub'

describe('scrub', () => {
  it('drops fragments and filters sensitive query parameters', () => {
    expect(scrubUrl('https://app.test/sign-in/link#token=abc.def')).toBe(
      'https://app.test/sign-in/link',
    )
    expect(scrubUrl('/events?page=2&token=s3cret&email=maya%40example.org')).toBe(
      '/events?page=2&token=[filtered]&email=[filtered]',
    )
  })

  it('replaces email addresses and URLs inside free text', () => {
    const text = scrubText(
      'No account for maya@example.org at https://app.test/sign-in/link#token=abc',
    )
    expect(text).toBe('No account for [email] at https://app.test/sign-in/link')
  })

  it('cleans events and breadcrumbs before they are sent', () => {
    const event = scrubEvent({
      message: 'failed for maya@example.org',
      request: {
        url: 'https://app.test/sign-in/link#token=abc',
        query_string: 'token=abc',
        headers: { Cookie: 'x' },
      },
      exception: { values: [{ value: 'Bad code for sam@example.org' }] },
      breadcrumbs: [{ message: 'navigate', data: { from: '/a#token=1', to: '/b?code=123456' } }],
      user: { email: 'maya@example.org' },
    })
    const sent = JSON.stringify(event)
    expect(sent).not.toMatch(/example\.org|token=abc|token=1|123456|Cookie/)
    expect(event.request.url).toBe('https://app.test/sign-in/link')
    expect(event.breadcrumbs[0]?.data).toEqual({ from: '/a', to: '/b?code=[filtered]' })
    expect(scrubBreadcrumb({ message: 'fetch https://x.test/?key=1' }).message).toBe(
      'fetch https://x.test/?key=[filtered]',
    )
  })
})
