import { ArrowUpRightIcon } from 'lucide-react'

import { cn } from '../../components/cn'
import { formatDecimal, type Credit } from './data'
import { scrub } from './scenes'

/** On the yellow panel the usual yellow focus ring would vanish, so it turns black here. */
const panelLink = cn(
  'rounded-sm font-medium underline underline-offset-4',
  'focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-accent-foreground',
  'focus-visible:ring-offset-2 focus-visible:ring-offset-accent',
)

/**
 * "Before the first line of code": the people and work the build stands on, from the
 * hand-edited credits.json. Hours appear only where someone entered them.
 *
 * Scrolling in, the yellow panel opens as a growing circle and the cards fan in from the
 * sides, each settling at its own point of the scroll.
 */
export function Credits({ credits }: { credits: Credit[] }) {
  return (
    <section
      data-scene="cover"
      id="credits"
      aria-labelledby="credits-title"
      className="bs-scrub bs-a-wipe scroll-mt-8 overflow-clip rounded-lg bg-accent p-6 text-accent-foreground sm:p-10 lg:p-12"
      style={scrub(0.02, 0.4)}
    >
      <div className="max-w-2xl space-y-3">
        <h2 id="credits-title" className="text-3xl sm:text-4xl">
          Before the first line of code
        </h2>
        <p className="text-lg">
          The code came last. PathCreators began as a FaithTech hackathon team's brainstorm, it
          builds on FaithTech's own work, and people directed the agents that wrote it.
        </p>
      </div>
      <ul className="mt-8 grid gap-4 sm:grid-cols-2">
        {credits.map((credit, index) => (
          <CreditCard key={`${credit.role}-${credit.who}`} credit={credit} order={index} />
        ))}
      </ul>
    </section>
  )
}

/**
 * Where a card starts as the panel opens: left-column cards from the left, right-column ones
 * from the right, lower ones further down, each landing a little later (parallax).
 */
function fan(order: number) {
  const side = order % 2 === 0 ? -1 : 1
  const row = Math.floor(order / 2)
  return scrub(0.06 + Math.min(order, 6) * 0.03, 0.36 + Math.min(order, 6) * 0.05, {
    '--fan-x': side * 96,
    '--fan-y': 180 + row * 90,
    '--fan-r': side * 4,
  })
}

function CreditCard({ credit, order }: { credit: Credit; order: number }) {
  const name = credit.who.trim() || credit.role
  const showRole = name !== credit.role
  return (
    <li
      className="bs-scrub bs-a-fan flex flex-col gap-3 rounded-lg border border-accent-foreground/25 p-5"
      style={fan(order)}
    >
      <div className="space-y-1">
        <h3 className="text-xl">{name}</h3>
        {showRole && <p className="text-sm font-semibold">{credit.role}</p>}
      </div>
      <p>{credit.contribution}</p>
      {credit.hours_from_stats ? (
        <p className="mt-auto text-sm">
          <a href="#effort" className={panelLink}>
            Their time: see the plan against the clock
          </a>
        </p>
      ) : (
        credit.hours !== null && (
          <p className="mt-auto font-display text-2xl" data-testid="credit-hours">
            {formatDecimal(credit.hours)} {credit.hours === 1 ? 'hour' : 'hours'}
          </p>
        )
      )}
      {credit.link && (
        <p className="text-sm">
          <a href={credit.link} className={cn(panelLink, 'inline-flex items-center gap-1')}>
            Read more
            <span className="sr-only"> about {name}</span>
            <ArrowUpRightIcon className="size-4" aria-hidden="true" />
          </a>
        </p>
      )}
    </li>
  )
}
