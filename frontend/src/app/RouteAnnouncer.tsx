import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { useLocation } from 'react-router'

const APP_NAME = 'PathCreators'
/** The page counts as loaded once its heading has stayed the same this long, with nothing
 * still loading... */
const SETTLE_MS = 400
/** ...or after this long, whatever is on the page then. */
const SETTLE_MAX_MS = 5000
/** How often to look. */
const CHECK_MS = 100
/** Empty the live region again after this long, so it never sits in the reading order. */
const CLEAR_AFTER_MS = 1500

/** The page's name: its first <h1> inside main. */
function pageHeading(main: HTMLElement): string {
  return main.querySelector('h1')?.textContent.replace(/\s+/g, ' ').trim() ?? ''
}

function titleFor(heading: string): string {
  if (!heading) return APP_NAME
  return heading.includes(APP_NAME) ? heading : `${heading} · ${APP_NAME}`
}

/**
 * What a single-page app must do by hand that a full page load does for free (E11.S3, NFR-10):
 *
 * - The tab's title names the page (WCAG 2.4.2): "<the page's h1> · PathCreators", kept up to
 *   date as the page loads (the h1 often changes from "Your team page" to the team's name).
 * - After the person moves to another page, focus goes to the start of its content instead of
 *   staying on a link that may be gone (2.4.3). A page that already put focus somewhere in its
 *   content (the sign-in code field, a section heading) keeps it.
 * - The new page's name is announced in a polite live region (4.1.3) once the page has loaded:
 *   its heading has stopped changing and no request is still loading (at most 5 seconds). The
 *   region is emptied again afterwards, and sits outside main, so reading the page never
 *   repeats the name. The same name twice in a row is still announced.
 *
 * Opening the app is not a page change, and nor is a redirect before the person has done
 * anything (a signed-out link sends them to sign-in): focus stays at the top, so the skip link
 * is the first Tab stop. Changes of only the query or the hash (an intake step, a team-page
 * section) are left to the page, which moves focus itself.
 */
export function RouteAnnouncer({
  mainId,
  layoutKey,
}: {
  mainId: string
  /** Changes when the shell swaps its frame (and so its main element): watch the new one. */
  layoutKey?: string
}) {
  const { pathname } = useLocation()
  const client = useQueryClient()
  const [message, setMessage] = useState('')
  const previous = useRef<string | null>(null)
  const acted = useRef(false)

  // Has the person done anything yet? Until then, a change of path is a redirect.
  useEffect(() => {
    const mark = () => {
      acted.current = true
    }
    window.addEventListener('keydown', mark, true)
    window.addEventListener('pointerdown', mark, true)
    return () => {
      window.removeEventListener('keydown', mark, true)
      window.removeEventListener('pointerdown', mark, true)
    }
  }, [])

  useEffect(() => {
    const main = document.getElementById(mainId)
    if (!main) return
    const sync = () => {
      const title = titleFor(pageHeading(main))
      if (document.title !== title) document.title = title
    }
    sync()
    const observer = new MutationObserver(sync)
    observer.observe(main, { subtree: true, childList: true, characterData: true })
    return () => {
      observer.disconnect()
    }
  }, [mainId, layoutKey])

  useEffect(() => {
    const before = previous.current
    previous.current = pathname
    if (before === null || before === pathname || !acted.current) return
    const main = document.getElementById(mainId)
    if (!main) return
    const active = document.activeElement
    if (!active || active === document.body || !main.contains(active)) {
      main.focus({ preventScroll: true })
    }

    const started = Date.now()
    let heading = pageHeading(main)
    let changedAt = started
    const observer = new MutationObserver(() => {
      const now = pageHeading(main)
      if (now === heading) return
      heading = now
      changedAt = Date.now()
    })
    observer.observe(main, { subtree: true, childList: true, characterData: true })

    let timer = 0
    const check = () => {
      const now = Date.now()
      const settled = now - changedAt >= SETTLE_MS && client.isFetching() === 0
      if (!settled && now - started < SETTLE_MAX_MS) {
        timer = window.setTimeout(check, CHECK_MS)
        return
      }
      observer.disconnect()
      setMessage(pageHeading(main) || APP_NAME)
      timer = window.setTimeout(() => {
        setMessage('')
      }, CLEAR_AFTER_MS)
    }
    // Empty first, so the same name as last time is still a change that gets announced.
    timer = window.setTimeout(() => {
      setMessage('')
      timer = window.setTimeout(check, CHECK_MS)
    }, 0)
    return () => {
      observer.disconnect()
      window.clearTimeout(timer)
    }
  }, [pathname, mainId, client])

  return (
    <div aria-live="polite" aria-atomic="true" className="sr-only" data-testid="route-announcer">
      {message}
    </div>
  )
}
