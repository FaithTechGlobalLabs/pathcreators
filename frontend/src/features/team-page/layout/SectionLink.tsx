import type { ReactNode } from 'react'
import { useLocation, useNavigate } from 'react-router'

import { cn } from '../../../components/cn'
import { linkClass } from '../../teams/format'
import { sectionHref, useSectionOnPage } from './sectionNav'

/**
 * A link to another section of the team page: a real `?tab=…#section-<id>` link (it works with
 * "open in new tab" and without JavaScript). Following it opens the section's tab, adds the
 * address to the history (so Back returns) and moves focus to the section's heading (the team
 * page does that once the tab is showing). Renders nothing, wrapper included, when that section
 * isn't on this person's page. Without `children` it reads the section's `linkLabel`
 * ("Go to your app").
 */
export function SectionLink({
  to,
  children,
  className,
  wrapper,
}: {
  to: string
  children?: ReactNode
  className?: string
  /** Put the link in its own paragraph with these classes. */
  wrapper?: string
}) {
  const section = useSectionOnPage(to)
  const navigate = useNavigate()
  const location = useLocation()
  if (section === undefined) return null
  const href = sectionHref(to, section.tab, location.search)
  const link = (
    <a
      href={href}
      className={cn(linkClass, className)}
      onClick={(event) => {
        if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
        event.preventDefault()
        void navigate(href, { preventScrollReset: true })
      }}
    >
      {children ?? section.linkLabel}
    </a>
  )
  return wrapper === undefined ? link : <p className={wrapper}>{link}</p>
}
