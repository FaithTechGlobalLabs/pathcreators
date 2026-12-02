import { describe, expect, it } from 'vitest'

import { ApiError } from '../../app/auth/session'
import { CATCH_ALL, errorMessage } from './api'

describe('errorMessage', () => {
  it('uses the API’s own words for an unconfirmed email (#4)', () => {
    const message =
      'Confirm your email address first: sign in with the link or code we email you, then register your team.'
    expect(errorMessage(new ApiError(403, 'email_unconfirmed', message))).toBe(message)
  })

  it('falls back to the catch-all for codes it does not know', () => {
    expect(errorMessage(new ApiError(500, 'boom', 'internal'))).toBe(CATCH_ALL)
  })
})
