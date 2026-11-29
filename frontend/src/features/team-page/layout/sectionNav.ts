import { createContext, useContext } from 'react'

import { sectionHeadingId } from './arrange'

export interface SectionOnPage {
  title: string
  /** The words for a link to it ("Go to your app"). */
  linkLabel: string
}

/** The sections on this person's page right now, by id. Set by the team page. */
export const SectionsOnPage = createContext<ReadonlyMap<string, SectionOnPage>>(new Map())

/** A section if it is on this person's page, else `undefined` (don't link). */
export function useSectionOnPage(sectionId: string): SectionOnPage | undefined {
  return useContext(SectionsOnPage).get(sectionId)
}

/**
 * Scroll to a section and move keyboard and screen-reader focus to its heading, so the next Tab
 * continues from there. Returns false if the section isn't on the page.
 */
export function goToSection(sectionId: string): boolean {
  const heading = document.getElementById(sectionHeadingId(sectionId))
  if (!heading) return false
  // jsdom has neither matchMedia nor scrollIntoView.
  if ('matchMedia' in window && 'scrollIntoView' in heading) {
    const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    heading.scrollIntoView({ behavior: reduce ? 'auto' : 'smooth', block: 'start' })
  }
  heading.focus({ preventScroll: true })
  return true
}
