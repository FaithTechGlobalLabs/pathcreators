import { describe, expect, it } from 'vitest'

import { cleanUsername } from './github'
import { minutesLeft, reachableUpTo, stepFromParam, stepStates, stepsFor } from './steps'
import { DANIEL_GITHUB, MAC, makeIntake } from './testing'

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

  it('never shows a step done before you reach it (#13, #30)', () => {
    // A participant: laptop and GitHub aren't required of them, so they aren't "missing".
    const participant = makeIntake({ is_builder: false })
    const theirs = stepsFor(participant)
    expect(stepStates(participant, theirs, 0)).toEqual([
      'current',
      'upcoming',
      'upcoming',
      'upcoming',
      'upcoming',
    ])
    // A builder who just saved their GitHub username: everything required is in (complete),
    // but "Anything else" and the review are still ahead.
    const builder = makeIntake({
      answers: {
        skill_level: 'some_experience',
        roles: ['design'],
        device: MAC,
        github: DANIEL_GITHUB,
      },
    })
    expect(stepStates(builder, stepsFor(builder), 3)).toEqual([
      'complete',
      'complete',
      'complete',
      'current',
      'upcoming',
    ])
    // Back on the first step to change it: answered steps ahead stay done; the rest don't.
    expect(stepStates(builder, stepsFor(builder), 0)).toEqual([
      'current',
      'complete',
      'complete',
      'upcoming',
      'upcoming',
    ])
    // Been to the review, then back to change the laptop: nothing ahead turns "done" for having
    // been there (it reads the same after a reload), but the review stays reachable.
    expect(stepStates(builder, stepsFor(builder), 1)).toEqual([
      'complete',
      'current',
      'complete',
      'upcoming',
      'upcoming',
    ])
    expect(reachableUpTo(builder, stepsFor(builder), 1)).toBe(4)
    // Finished: all done.
    expect(stepStates(builder, stepsFor(builder), 5).every((s) => s === 'complete')).toBe(true)
  })

  it('a participant who saved "About you" sees the later steps still to do (#13)', () => {
    // Everything required of a participant is in after the first step, so the API says the
    // intake is complete; the steps ahead are still not done, wherever they came from.
    const participant = makeIntake({
      is_builder: false,
      answers: { skill_level: 'some_experience', roles: ['design'] },
    })
    expect(participant.status).toBe('complete')
    const theirs = stepsFor(participant)
    for (const current of [1, 2, 3]) {
      const states = stepStates(participant, theirs, current)
      expect(states.slice(current + 1).every((s) => s === 'upcoming')).toBe(true)
    }
    // On the review (where a returning participant lands), the steps behind are passed.
    expect(stepStates(participant, theirs, 4)).toEqual([
      'complete',
      'complete',
      'complete',
      'complete',
      'current',
    ])
    // Back to "Laptop" from there: GitHub, "Anything else" and the review aren't done, but the
    // review can still be reached from the stepper.
    expect(stepStates(participant, theirs, 1)).toEqual([
      'complete',
      'current',
      'upcoming',
      'upcoming',
      'upcoming',
    ])
    expect(reachableUpTo(participant, theirs, 1)).toBe(4)
    // Still missing answers: only as far as you have been.
    expect(reachableUpTo(makeIntake(), stepsFor(makeIntake()), 2)).toBe(2)
  })

  it('reads a GitHub username however it is pasted', () => {
    expect(cleanUsername(' @maya-builds ')).toBe('maya-builds')
    expect(cleanUsername('https://github.com/maya-builds/')).toBe('maya-builds')
    expect(cleanUsername('github.com/Octo-Pcdemo-X9')).toBe('Octo-Pcdemo-X9')
  })
})
