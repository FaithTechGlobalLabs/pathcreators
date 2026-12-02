import { describe, expect, it } from 'vitest'

import { GUIDE_URL, guideHref, guidePage } from './guide'

describe('the user guide links (app/guide.ts)', () => {
  it('opens the tutorial for each role, or the start page', () => {
    expect(GUIDE_URL).toBe('/guide/')
    expect(guideHref('admin')).toBe('/guide/tutorials/admin.html')
    expect(guideHref('manager')).toBe('/guide/tutorials/organiser.html')
    expect(guideHref('leader')).toBe('/guide/tutorials/team-leader.html')
    expect(guideHref('builder')).toBe('/guide/tutorials/builder.html')
    expect(guideHref('participant')).toBe('/guide/tutorials/team-member.html')
    expect(guideHref('newcomer')).toBe('/guide/')
    expect(guideHref(undefined)).toBe('/guide/')
  })

  it('links a how-to page', () => {
    expect(guidePage('how-to/team-member/ask-for-help')).toBe(
      '/guide/how-to/team-member/ask-for-help.html',
    )
  })
})
