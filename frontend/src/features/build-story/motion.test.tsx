import { act, render, renderHook, screen } from '@testing-library/react'
import { useRef } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { BuildStoryPage } from './BuildStoryPage'
import { CountUp } from './CountUp'
import { useCountUp, useInView } from './motion'
import { motionMode, PAGE_RANGE, sceneProgress, useScrollScenes } from './scenes'

/** requestAnimationFrame under the test's control: `flush(t)` runs the queued frames at t ms. */
let frames: FrameRequestCallback[] = []
function flush(time: number) {
  const queued = frames
  frames = []
  act(() => {
    queued.forEach((callback) => {
      callback(time)
    })
  })
}

/** An IntersectionObserver whose targets come into view when the test says so. */
const observers: { callback: IntersectionObserverCallback; targets: Element[] }[] = []
class FakeIntersectionObserver {
  readonly targets: Element[] = []
  readonly callback: IntersectionObserverCallback
  constructor(callback: IntersectionObserverCallback) {
    this.callback = callback
    observers.push(this)
  }
  observe(target: Element) {
    this.targets.push(target)
  }
  unobserve() {}
  disconnect() {}
  takeRecords() {
    return []
  }
}
function showAll() {
  act(() => {
    for (const observer of observers) {
      observer.callback(
        observer.targets.map((target) => ({ target, isIntersecting: true }) as never),
        observer as never,
      )
    }
  })
}

function stubReducedMotion(reduce: boolean) {
  vi.stubGlobal(
    'matchMedia',
    (query: string) =>
      ({
        matches: reduce && query.includes('reduce'),
        media: query,
        addEventListener: () => undefined,
        removeEventListener: () => undefined,
      }) as unknown as MediaQueryList,
  )
}

/** What a screen reader gets: the text with aria-hidden parts left out. */
function spokenText(element: Element): string {
  let text = ''
  element.childNodes.forEach((node) => {
    if (node.nodeType === Node.TEXT_NODE) text += node.textContent ?? ''
    else if (node instanceof Element && node.getAttribute('aria-hidden') !== 'true') {
      text += spokenText(node)
    }
  })
  return text
}

beforeEach(() => {
  frames = []
  observers.length = 0
  vi.stubGlobal('requestAnimationFrame', (callback: FrameRequestCallback) => {
    frames.push(callback)
    return frames.length
  })
  vi.stubGlobal('cancelAnimationFrame', () => undefined)
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('useCountUp', () => {
  it('counts from 0 and reaches exactly the final value', () => {
    const { result } = renderHook(() =>
      useCountUp(191606, { enabled: true, start: true, duration: 800 }),
    )
    expect(result.current).toBe(0)
    flush(1000)
    flush(1400)
    expect(result.current).toBeGreaterThan(0)
    expect(result.current).toBeLessThan(191606)
    flush(1800)
    expect(result.current).toBe(191606)
    expect(frames).toHaveLength(0)
  })

  it('waits for its delay, and does not start before it is told to', () => {
    const { result, rerender } = renderHook(
      ({ start }) => useCountUp(55, { enabled: true, start, delay: 300, duration: 500 }),
      { initialProps: { start: false } },
    )
    expect(frames).toHaveLength(0)
    expect(result.current).toBe(0)
    rerender({ start: true })
    flush(0)
    flush(250)
    expect(result.current).toBe(0)
    flush(800)
    expect(result.current).toBe(55)
  })

  it('without motion it is the final value from the first render, with no frames', () => {
    const { result } = renderHook(() => useCountUp(3779, { enabled: false, start: false }))
    expect(result.current).toBe(3779)
    expect(frames).toHaveLength(0)
  })
})

describe('CountUp', () => {
  it('screen readers only ever get the final value; the moving digits are hidden from them', () => {
    stubReducedMotion(false)
    vi.stubGlobal('IntersectionObserver', FakeIntersectionObserver)
    const { container } = render(<CountUp value={191606} />)
    const counter = screen.getByTestId('count-up')
    // Before it is on screen the digits show 0, but what is spoken is the final value.
    expect(counter.querySelector('.bs-count-digits')).toHaveTextContent(/^0$/)
    expect(spokenText(container)).toBe('191,606')
    showAll()
    flush(0)
    flush(400)
    expect(counter.querySelector('.bs-count-digits')?.textContent).not.toBe('191,606')
    expect(spokenText(container)).toBe('191,606')
    flush(800)
    expect(counter.querySelector('.bs-count-digits')).toHaveTextContent('191,606')
    expect(spokenText(container)).toBe('191,606')
  })

  it('with reduced motion it is plain text with the final value at once', () => {
    stubReducedMotion(true)
    vi.stubGlobal('IntersectionObserver', FakeIntersectionObserver)
    render(<CountUp value={60} format={(value) => `≈${value}×`} />)
    expect(screen.getByText('≈60×')).not.toHaveAttribute('aria-hidden')
    expect(screen.queryByTestId('count-up')).toBeNull()
    expect(frames).toHaveLength(0)
  })

  it('without IntersectionObserver it is plain text with the final value', () => {
    stubReducedMotion(false)
    render(<CountUp value={3779} />)
    expect(screen.getByText('3,779')).toBeVisible()
    expect(screen.queryByTestId('count-up')).toBeNull()
  })
})

describe('reveal', () => {
  it('without IntersectionObserver nothing starts hidden and every number is final', () => {
    stubReducedMotion(false)
    const { container } = render(<BuildStoryPage />)
    expect(container.querySelector('[data-reveal="hidden"]')).toBeNull()
    expect(container.querySelector('[data-reveal]')).toHaveAttribute('data-reveal', 'static')
    expect(screen.queryAllByTestId('count-up')).toHaveLength(0)
    // The live figure changes as the history grows; any "≈N×" final value counts.
    expect(screen.getByText(/^≈\d+×$/, { selector: 'dd span' })).toBeVisible()
  })

  it('with an observer the hero waits for it, then shows', () => {
    stubReducedMotion(false)
    vi.stubGlobal('IntersectionObserver', FakeIntersectionObserver)
    function Probe() {
      const { ref, inView, animate } = useInView<HTMLDivElement>()
      return <div ref={ref} data-testid="probe" data-in-view={inView} data-animate={animate} />
    }
    render(<Probe />)
    expect(screen.getByTestId('probe')).toHaveAttribute('data-in-view', 'false')
    showAll()
    expect(screen.getByTestId('probe')).toHaveAttribute('data-in-view', 'true')
  })
})

describe('scroll scenes', () => {
  it('matches the CSS ranges: page, cover and contain', () => {
    const vh = 800
    expect(sceneProgress('page', { top: 0, height: 0 }, vh, 0)).toBe(0)
    expect(sceneProgress('page', { top: 0, height: 0 }, vh, PAGE_RANGE * vh)).toBe(1)
    // cover: top edge at the bottom of the screen → 0; bottom edge at the top → 1.
    expect(sceneProgress('cover', { top: vh, height: 200 }, vh, 0)).toBe(0)
    expect(sceneProgress('cover', { top: -200, height: 200 }, vh, 0)).toBe(1)
    expect(sceneProgress('cover', { top: 300, height: 200 }, vh, 0)).toBeCloseTo(0.5)
    // contain, taller than the screen: top at the top → 0; bottom at the bottom → 1.
    expect(sceneProgress('contain', { top: 0, height: 1600 }, vh, 0)).toBe(0)
    expect(sceneProgress('contain', { top: -400, height: 1600 }, vh, 0)).toBeCloseTo(0.5)
    expect(sceneProgress('contain', { top: -800, height: 1600 }, vh, 0)).toBe(1)
    // Always clamped, never NaN.
    expect(sceneProgress('cover', { top: 5000, height: 10 }, vh, 0)).toBe(0)
    expect(sceneProgress('contain', { top: 0, height: vh }, vh, 0)).toBe(0)
  })

  it('picks the driver: off with reduced motion, CSS timelines where supported, else script', () => {
    vi.stubGlobal('CSS', { supports: () => true })
    expect(motionMode(true)).toBe('off')
    expect(motionMode(false)).toBe('timeline')
    vi.stubGlobal('CSS', { supports: () => false })
    expect(motionMode(false)).toBe('js')
  })

  it('the script driver writes each scene’s progress to --p as the page scrolls', () => {
    stubReducedMotion(false)
    vi.stubGlobal('CSS', { supports: () => false })
    vi.stubGlobal('innerHeight', 800)
    let top = 800
    function Scenes() {
      const root = useRef<HTMLDivElement>(null)
      const mode = useScrollScenes(root)
      return (
        <div ref={root} data-motion={mode} data-testid="root">
          <section data-scene="cover" data-testid="scene" />
        </div>
      )
    }
    render(<Scenes />)
    const scene = screen.getByTestId('scene')
    scene.getBoundingClientRect = () => ({ top, height: 200 }) as DOMRect
    expect(screen.getByTestId('root')).toHaveAttribute('data-motion', 'js')

    top = 300
    act(() => {
      window.dispatchEvent(new Event('scroll'))
    })
    flush(16)
    expect(scene.style.getPropertyValue('--p')).toBe('0.5000')

    top = -500
    act(() => {
      window.dispatchEvent(new Event('scroll'))
    })
    flush(32)
    expect(scene.style.getPropertyValue('--p')).toBe('1.0000')
  })

  it('with reduced motion nothing is driven', () => {
    stubReducedMotion(true)
    function Scenes() {
      const root = useRef<HTMLDivElement>(null)
      return <div ref={root} data-testid="root" data-motion={useScrollScenes(root)} />
    }
    render(<Scenes />)
    expect(screen.getByTestId('root')).toHaveAttribute('data-motion', 'off')
  })
})
