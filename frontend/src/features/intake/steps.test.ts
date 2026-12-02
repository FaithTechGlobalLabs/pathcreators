import { describe, expect, it } from 'vitest'

import { cleanUsername } from './github'
import { minutesLeft, stepFromParam, stepStates, stepsFor } from './steps'
import { makeIntake } from './testing'

describe('intake steps', () => {
  const intake = makeIntake()
  const steps = stepsFor(intake)

  it('has five steps, and old step names still land', () => {
    expect(steps.map((s) => s.id)).toEqual(['about', 'device', 'github', 'needs', 'review'])
    expect(stepFromParam('skill', steps)).toBe('about')
    expect(stepFromParam('roles', steps)).toBe('about')
    expect(stepFromParam('project', steps)).toBe('needs')
    expect(stepFromParam('nope', steps)).toBeNull()
  })

  it('marks a step done only when its answers are in, and counts the minutes left', () => {
    const states = stepStates(intake, steps, 0)
    expect(states).toEqual(['current', 'upcoming', 'upcoming', 'upcoming', 'upcoming'])
    expect(minutesLeft(states, steps)).toBe(4)
    // On the review with everything missing: the answer steps need attention.
    expect(stepStates(intake, steps, 4)).toEqual([
      'attention',
      'attention',
      'attention',
      'complete',
      'current',
    ])
  })

  it('reads a GitHub username however it is pasted', () => {
    expect(cleanUsername(' @maya-builds ')).toBe('maya-builds')
    expect(cleanUsername('https://github.com/maya-builds/')).toBe('maya-builds')
    expect(cleanUsername('github.com/Octocat')).toBe('Octocat')
  })
})
