import { ArrowUpRightIcon } from 'lucide-react'

import { cn } from '../../components/cn'
import { formatDecimal, type Credit } from './data'

/** On the yellow panel the usual yellow focus ring would vanish, so it turns black here. */
const panelLink = cn(
  'rounded-sm font-medium underline underline-offset-4',
  'focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-accent-foreground',
  'focus-visible:ring-offset-2 focus-visible:ring-offset-accent',
)

/**
 * "Before the first line of code": the people and work the build stands on, from the
 * hand-edited credits.json. Hours appear only where someone entered them.
 */
export function Credits({ credits }: { credits: Credit[] }) {
  return (
    <section
      id="credits"
      aria-labelledby="credits-title"
      className="scroll-mt-8 rounded-lg bg-accent p-6 text-accent-foreground sm:p-10 lg:p-12"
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
        {credits.map((credit) => (
          <CreditCard key={`${credit.role}-${credit.who}`} credit={credit} />
        ))}
      </ul>
    </section>
  )
}

function CreditCard({ credit }: { credit: Credit }) {
  const name = credit.who.trim() || credit.role
  const showRole = name !== credit.role
  return (
    <li className="flex flex-col gap-3 rounded-lg border border-accent-foreground/25 p-5">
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
