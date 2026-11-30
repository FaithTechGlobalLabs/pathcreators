import { useEffect, type CSSProperties, type RefObject } from 'react'

import { usePrefersReducedMotion } from './motion'

/**
 * Scroll-scrubbed scenes. A scene is an element marked `data-scene="<kind>"`; its progress runs
 * from 0 to 1 as the page scrolls past it, and back again when scrolling up. Inside it, each
 * moving part (class `bs-scrub` plus an animation class) plays its @keyframes over its own
 * slice of that progress, `--from` to `--to` (`scrub()`).
 *
 * Two drivers play the same keyframes (build-story.css):
 * - `timeline`: CSS scroll-driven animations (`view-timeline`, `animation-range`), where the
 *   browser supports them. No script runs while scrolling.
 * - `js`: elsewhere, one passive scroll listener and requestAnimationFrame write each scene's
 *   progress to `--p`, and the CSS turns it into a paused animation's position.
 * - `off`: reduced motion (or nothing to drive it with): no scroll-linked motion and no
 *   pinning, everything in its final state. Without the page's script the attribute is never
 *   set, which is the same.
 *
 * Scrolling itself is never touched: no wheel or touch handlers, no smooth-scroll overrides.
 */
export type SceneKind = 'page' | 'cover' | 'contain'
export type MotionMode = 'off' | 'timeline' | 'js'

/** `page` scenes play over the first 90% of a screen's height of scrolling (the hero). */
export const PAGE_RANGE = 0.9

function clamp01(value: number): number {
  return Number.isFinite(value) ? Math.min(1, Math.max(0, value)) : 0
}

/**
 * A scene's progress, matching the CSS ranges exactly:
 * - `page`: from the top of the page down 90% of a screen (`scroll(root)`, 0 to 90vh);
 * - `cover`: from the scene's top edge entering at the bottom of the screen to its bottom edge
 *   leaving at the top (`view()` cover);
 * - `contain`: a tall pinned scene, from its top at the top of the screen to its bottom at the
 *   bottom of the screen (`view()` contain).
 */
export function sceneProgress(
  kind: SceneKind,
  { top, height }: { top: number; height: number },
  viewport: number,
  scrollY: number,
): number {
  switch (kind) {
    case 'page':
      return clamp01(scrollY / (PAGE_RANGE * viewport))
    case 'cover':
      return clamp01((viewport - top) / (viewport + height))
    case 'contain':
      return height > viewport
        ? clamp01(-top / (height - viewport))
        : clamp01((viewport - top - height) / (viewport - height))
  }
}

function supportsScrollTimelines(): boolean {
  const css = (globalThis as { CSS?: { supports?: (query: string) => boolean } }).CSS
  return typeof css?.supports === 'function' && css.supports('animation-timeline: view()')
}

function canRunFrames(): boolean {
  return typeof (window as { requestAnimationFrame?: unknown }).requestAnimationFrame === 'function'
}

export function motionMode(reduced: boolean): MotionMode {
  if (reduced) return 'off'
  if (supportsScrollTimelines()) return 'timeline'
  return canRunFrames() ? 'js' : 'off'
}

/** One moving part's slice of its scene's progress, plus any custom properties it reads. */
export function scrub(
  from: number,
  to: number,
  extra: Record<`--${string}`, string | number> = {},
): CSSProperties {
  return { '--from': from, '--to': to, ...extra } as CSSProperties
}

function kindOf(scene: HTMLElement): SceneKind {
  const kind = scene.dataset.scene
  return kind === 'page' || kind === 'contain' ? kind : 'cover'
}

/**
 * Drives the scenes under `root` and says which driver runs. Put the result on the root as
 * `data-motion`. Also, in both drivers:
 * - marks scenes near the screen `data-active`, so only they get `will-change`;
 * - measures each pinned stage (`data-stage`) as `--stage-h`, so a stage taller than the
 *   screen pins with its bottom in view instead of hiding it.
 */
export function useScrollScenes(root: RefObject<HTMLElement | null>): MotionMode {
  const reduced = usePrefersReducedMotion()
  const mode = motionMode(reduced)

  useEffect(() => {
    const element = root.current
    if (!element || mode === 'off') return
    const scenes = Array.from(element.querySelectorAll<HTMLElement>('[data-scene]'))
    const stages = Array.from(element.querySelectorAll<HTMLElement>('[data-stage]'))
    const cleanups: (() => void)[] = []

    if (typeof (window as { ResizeObserver?: unknown }).ResizeObserver === 'function') {
      const sizes = new ResizeObserver((entries) => {
        for (const entry of entries) {
          const stage = entry.target as HTMLElement
          stage.style.setProperty('--stage-h', `${Math.ceil(stage.offsetHeight)}px`)
        }
      })
      stages.forEach((stage) => {
        sizes.observe(stage)
      })
      cleanups.push(() => {
        sizes.disconnect()
      })
    }

    if (typeof (window as { IntersectionObserver?: unknown }).IntersectionObserver === 'function') {
      const near = new IntersectionObserver(
        (entries) => {
          for (const entry of entries) {
            entry.target.toggleAttribute('data-active', entry.isIntersecting)
          }
        },
        { rootMargin: '25% 0px' },
      )
      scenes.forEach((scene) => {
        near.observe(scene)
      })
      cleanups.push(() => {
        near.disconnect()
      })
    }

    if (mode === 'js') {
      let frame = 0
      const update = () => {
        frame = 0
        const viewport = window.innerHeight
        const scrollY = window.scrollY
        // Read every position first, then write, so the browser lays out once per frame.
        const values = scenes.map((scene) =>
          sceneProgress(kindOf(scene), scene.getBoundingClientRect(), viewport, scrollY).toFixed(4),
        )
        scenes.forEach((scene, index) => {
          const value = values[index] ?? '0'
          if (scene.style.getPropertyValue('--p') !== value) scene.style.setProperty('--p', value)
        })
      }
      const schedule = () => {
        if (!frame) frame = requestAnimationFrame(update)
      }
      update()
      window.addEventListener('scroll', schedule, { passive: true })
      window.addEventListener('resize', schedule, { passive: true })
      cleanups.push(() => {
        window.removeEventListener('scroll', schedule)
        window.removeEventListener('resize', schedule)
        cancelAnimationFrame(frame)
      })
    }

    return () => {
      cleanups.forEach((cleanup) => {
        cleanup()
      })
    }
  }, [root, mode])

  return mode
}
