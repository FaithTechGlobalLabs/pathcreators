import {
  useEffect,
  useRef,
  useState,
  useSyncExternalStore,
  type CSSProperties,
  type RefObject,
} from 'react'

/**
 * The page's motion, as progressive enhancement: everything starts at its final state, and
 * only a browser that can observe visibility, and a person who hasn't asked for less motion,
 * gets the reveals and count-ups. Without IntersectionObserver, or with
 * `prefers-reduced-motion: reduce`, content is simply there, numbers included.
 */

const REDUCE = '(prefers-reduced-motion: reduce)'

/** Some environments (old browsers, jsdom) name matchMedia without implementing it. */
function hasMatchMedia(): boolean {
  return typeof (window as { matchMedia?: unknown }).matchMedia === 'function'
}

function subscribeToMotionPreference(onChange: () => void) {
  if (!hasMatchMedia()) return () => undefined
  const query = window.matchMedia(REDUCE)
  query.addEventListener('change', onChange)
  return () => {
    query.removeEventListener('change', onChange)
  }
}

export function prefersReducedMotion(): boolean {
  return hasMatchMedia() && window.matchMedia(REDUCE).matches
}

/** True when the person asked for less motion. Follows the setting if it changes. */
export function usePrefersReducedMotion(): boolean {
  // On a server there is no setting to read: assume less motion, so nothing starts hidden.
  return useSyncExternalStore(subscribeToMotionPreference, prefersReducedMotion, () => true)
}

/** Can this browser run the page's motion at all (it can tell when an element is on screen)? */
function canObserve(): boolean {
  const scope = window as { IntersectionObserver?: unknown; requestAnimationFrame?: unknown }
  return (
    typeof scope.IntersectionObserver === 'function' &&
    typeof scope.requestAnimationFrame === 'function'
  )
}

export interface InView<T extends Element> {
  ref: RefObject<T | null>
  /** The element has been on screen (or there is no motion, so it counts as seen). */
  inView: boolean
  /** Motion will run: false without an observer or with reduced motion. */
  animate: boolean
}

/**
 * Has the element been on screen yet? Answers once: after the first time it stays true. The
 * default margin waits until the element is a little way into the screen, so a reveal is seen.
 */
export function useInView<T extends Element>({
  rootMargin = '0px 0px -8% 0px',
}: { rootMargin?: string } = {}): InView<T> {
  const ref = useRef<T>(null)
  const reduced = usePrefersReducedMotion()
  const animate = !reduced && canObserve()
  const [seen, setSeen] = useState(false)

  useEffect(() => {
    const element = ref.current
    if (!element || seen || !animate) return
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          setSeen(true)
          observer.disconnect()
        }
      },
      { rootMargin },
    )
    observer.observe(element)
    return () => {
      observer.disconnect()
    }
  }, [seen, animate, rootMargin])

  return { ref, inView: seen || !animate, animate }
}

export type RevealState = 'static' | 'hidden' | 'shown'

/**
 * Props for an element that reveals itself (class `bs-reveal`) or its `bs-item` children
 * (class `bs-group`) the first time it scrolls into view. `static` means no motion: the CSS
 * hides nothing unless the state is `hidden`, which only a browser that will reveal it sets.
 */
export function useReveal<T extends Element>(options?: { rootMargin?: string }) {
  const { ref, inView, animate } = useInView<T>(options)
  const state: RevealState = !animate ? 'static' : inView ? 'shown' : 'hidden'
  return { ref, 'data-reveal': state }
}

/** A stagger step for a `bs-item` (or a bar), in milliseconds. */
export function delay(ms: number, variable: '--bs-delay' | '--bar-delay' = '--bs-delay') {
  return { [variable]: `${Math.round(ms)}ms` } as CSSProperties
}

/** Fast at first, settling gently: the same curve as the reveals in build-story.css. */
function easeOutCubic(t: number): number {
  return 1 - (1 - t) ** 3
}

/**
 * Counts from 0 up to `target` once `start` is true, over `duration` ms after `delay` ms, with
 * requestAnimationFrame. When `enabled` is false (reduced motion, no observer) it returns the
 * target from the first render: there is never an intermediate number to see.
 */
export function useCountUp(
  target: number,
  {
    enabled,
    start,
    duration = 800,
    delay: wait = 0,
  }: { enabled: boolean; start: boolean; duration?: number; delay?: number },
): number {
  const [progress, setProgress] = useState(0)

  useEffect(() => {
    if (!enabled || !start) return
    let frame = 0
    let startedAt: number | null = null
    const tick = (now: number) => {
      startedAt ??= now
      const t = Math.min(1, Math.max(0, (now - startedAt - wait) / Math.max(1, duration)))
      setProgress(t)
      if (t < 1) frame = requestAnimationFrame(tick)
    }
    frame = requestAnimationFrame(tick)
    return () => {
      cancelAnimationFrame(frame)
    }
  }, [enabled, start, duration, wait])

  if (!enabled || progress >= 1) return target
  return Math.round(target * easeOutCubic(progress))
}
