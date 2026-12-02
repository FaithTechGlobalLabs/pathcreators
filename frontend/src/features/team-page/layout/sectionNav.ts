import { createContext, useContext } from 'react'

import type { TeamPageTab } from '../registry'
import { sectionHeadingId } from './arrange'

export interface SectionOnPage {
  title: string
  /** The words for a link to it ("Go to your app"). */
  linkLabel: string
  /** The tab it is in. */
  tab: TeamPageTab
}

/** The sections on this person's page right now, by id. Set by the team page. */
export const SectionsOnPage = createContext<ReadonlyMap<string, SectionOnPage>>(new Map())

/** A section if it is on this person's page, else `undefined` (don't link). */
export function useSectionOnPage(sectionId: string): SectionOnPage | undefined {
  return useContext(SectionsOnPage).get(sectionId)
}

/** The address of a section: its tab (`?tab=`, left out for the Overview) and its heading. */
export function sectionHref(sectionId: string, tab: TeamPageTab, search = ''): string {
  const params = new URLSearchParams(search)
  if (tab === 'overview') params.delete('tab')
  else params.set('tab', tab)
  const query = params.toString()
  return `${query ? `?${query}` : ''}#${sectionHeadingId(sectionId)}`
}

/**
 * Scroll to a section and move keyboard and screen-reader focus to its heading, so the next Tab
 * continues from there. Returns false if the section isn't on the page (its tab isn't open).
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
