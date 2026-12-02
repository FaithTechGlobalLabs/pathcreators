import { describe, expect, it } from 'vitest'

import brandTokensJson from '../../../docs/brand/tokens.json?raw'
import { cn, MERGE_THEME } from './cn'

const tokens = JSON.parse(brandTokensJson) as {
  typography: { scale: Record<string, unknown> }
  elevation: Record<string, unknown>
  space: Record<string, unknown>
}
const names = (group: Record<string, unknown>) =>
  Object.keys(group).filter((k) => !k.startsWith('$'))

describe('cn', () => {
  it('knows every type role, elevation and space token', () => {
    expect(MERGE_THEME.text).toEqual(names(tokens.typography.scale))
    expect(MERGE_THEME.shadow).toEqual(names(tokens.elevation))
    expect(MERGE_THEME.spacing).toEqual(names(tokens.space))
  })

  it('keeps a text colour next to a type-scale size, and merges sizes and shadows', () => {
    expect(cn('text-muted-foreground', 'text-caption')).toBe('text-muted-foreground text-caption')
    expect(cn('text-sm', 'text-caption')).toBe('text-caption')
    expect(cn('shadow-sm', 'shadow-e1')).toBe('shadow-e1')
    expect(cn('p-6', 'p-card')).toBe('p-card')
  })
})
