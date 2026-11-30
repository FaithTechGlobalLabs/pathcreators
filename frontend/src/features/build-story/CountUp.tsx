import { formatCount } from './data'
import { useCountUp, useInView } from './motion'

/**
 * A number that counts up to its value once, the first time it is on screen.
 *
 * Screen readers only ever get the final value: it is in a visually hidden span from the first
 * render, and the moving digits are `aria-hidden`. An invisible copy of the final value holds
 * the width, so nothing around the number shifts while it counts. With reduced motion, or in a
 * browser that can't tell what is on screen, it is plain text with the final value.
 */
export function CountUp({
  value,
  format = formatCount,
  delay = 0,
  duration = 800,
}: {
  value: number
  /** Writes any value, the final one and every step on the way (e.g. "≈60×", "55 of 55"). */
  format?: (value: number) => string
  delay?: number
  duration?: number
}) {
  const { ref, inView, animate } = useInView<HTMLSpanElement>()
  const shown = useCountUp(value, { enabled: animate, start: inView, delay, duration })
  const final = format(value)
  if (!animate) return <span className="tabular-nums">{final}</span>
  return (
    <span ref={ref} className="bs-count tabular-nums" data-testid="count-up">
      <span className="sr-only">{final}</span>
      <span aria-hidden="true" className="bs-count-width">
        {final}
      </span>
      <span aria-hidden="true" className="bs-count-digits">
        {format(shown)}
      </span>
    </span>
  )
}
