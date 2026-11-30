import './build-story.css'

import { cn } from '../../components/cn'
import { CodeByLanguage, TestsPanel } from './CodeAndTests'
import { Credits } from './Credits'
import {
  buildStats,
  credits as defaultCredits,
  formatCount,
  formatDate,
  formatDecimal,
  formatDays,
  humanHours,
  plural,
  type BuildStats,
  type Credit,
} from './data'
import { EffortComparison } from './EffortComparison'

/**
 * "Built with AI" (public, no sign-in): how much was built, how well it's tested, and the plan's
 * estimate against the real time, all from the bundled build-stats.json. Marketing, not docs:
 * numbers only, no plan or story text.
 */
export function BuildStoryPage({
  stats = buildStats,
  credits = defaultCredits,
}: {
  stats?: BuildStats
  credits?: Credit[]
}) {
  const { effort, delivery } = stats
  return (
    <div className="space-y-20 pb-8 sm:space-y-28">
      <Hero stats={stats} />
      <Credits credits={credits} />
      <EffortComparison effort={effort} humanHours={humanHours(credits)} />
      <CodeByLanguage code={stats.code} />
      <TestsPanel tests={stats.tests} />
      <AlongTheWay delivery={delivery} languages={stats.code.languages.map((l) => l.name)} />
      <AboutTheNumbers stats={stats} />
    </div>
  )
}

function Hero({ stats }: { stats: BuildStats }) {
  const { effort, code, tests, delivery } = stats
  const weeks = Math.round(effort.planned_weeks)
  return (
    <section
      aria-labelledby="build-story-title"
      className="build-story-grid -mx-4 border-y px-4 py-12 sm:mx-0 sm:rounded-lg sm:border sm:px-10 sm:py-16 lg:px-14 lg:py-20"
    >
      <h1
        id="build-story-title"
        className="max-w-4xl text-4xl leading-display sm:text-5xl lg:text-6xl"
      >
        <span className="block">
          Planned for {weeks} {plural(weeks, 'week', 'weeks')}.
        </span>{' '}
        <span className="block">Built in {formatDays(effort.elapsed_days)}.</span>
      </h1>
      <p className="mt-6 max-w-2xl text-lg">
        PathCreators was built by AI agents working in parallel under human direction, in{' '}
        {formatDays(effort.elapsed_days)} from the first commit to the last. Every number on this
        page is counted from the code, its tests and its history.
      </p>

      <dl className="mt-10 grid grid-cols-2 gap-px border bg-border lg:grid-cols-4">
        <Stat label="lines of code" value={formatCount(code.total_lines)} />
        <Stat label="automated tests" value={formatCount(tests.total)} />
        <Stat
          label="user stories delivered"
          value={`${formatCount(delivery.stories_delivered)} of ${formatCount(delivery.stories_total)}`}
        />
        {effort.calendar_speedup !== null ? (
          <Stat
            label="sooner than planned (calendar time)"
            value={`≈${formatCount(effort.calendar_speedup)}×`}
            highlight
          />
        ) : (
          <Stat label="commits" value={formatCount(delivery.commits)} />
        )}
      </dl>
    </section>
  )
}

function Stat({
  label,
  value,
  highlight = false,
}: {
  label: string
  value: string
  highlight?: boolean
}) {
  return (
    <div
      className={cn(
        'flex flex-col gap-1 p-4 sm:p-6',
        highlight ? 'bg-primary text-primary-foreground' : 'bg-background',
      )}
    >
      <dt className={cn('order-2 text-sm', !highlight && 'text-muted-foreground')}>{label}</dt>
      <dd className="order-1 font-display text-3xl sm:text-4xl">{value}</dd>
    </div>
  )
}

function AlongTheWay({
  delivery,
  languages,
}: {
  delivery: BuildStats['delivery']
  languages: string[]
}) {
  const counters = [
    { label: 'commits on main', value: formatCount(delivery.commits) },
    {
      label: 'epics complete',
      value: `${formatCount(delivery.epics_delivered)} of ${formatCount(delivery.epics_total)}`,
    },
    {
      label: 'user stories delivered',
      value: `${formatCount(delivery.stories_delivered)} of ${formatCount(delivery.stories_total)}`,
    },
    ...(delivery.security_findings_fixed > 0
      ? [
          {
            label: 'security review findings fixed',
            value: formatCount(delivery.security_findings_fixed),
          },
        ]
      : []),
    { label: 'languages', value: formatCount(delivery.languages_used) },
  ]
  return (
    <section aria-labelledby="along-title" className="space-y-8">
      <h2 id="along-title" className="text-3xl sm:text-4xl">
        Along the way
      </h2>
      <dl className="grid grid-cols-2 gap-x-6 gap-y-8 sm:grid-cols-3 lg:grid-cols-5">
        {counters.map((counter) => (
          <div key={counter.label} className="flex flex-col gap-1 border-t pt-4">
            <dt className="order-2 text-sm text-muted-foreground">{counter.label}</dt>
            <dd className="order-1 font-display text-3xl">{counter.value}</dd>
          </div>
        ))}
      </dl>
      <ul className="flex flex-wrap gap-2" aria-label="Languages used">
        {languages.map((name) => (
          <li key={name} className="rounded-full border px-3 py-1 text-sm">
            {name}
          </li>
        ))}
      </ul>
    </section>
  )
}

function AboutTheNumbers({ stats }: { stats: BuildStats }) {
  const { effort } = stats
  return (
    <section aria-labelledby="about-title" className="max-w-3xl space-y-4 border-t pt-8 text-sm">
      <h2 id="about-title" className="text-xl">
        About these numbers
      </h2>
      <p className="text-base">
        AI agents built and reviewed the code under human direction. Real-world deployment and the
        pilot with people are still to come.
      </p>
      <ul className="list-disc space-y-2 pl-5 text-muted-foreground">
        <li>
          The estimate is the plan's own total for a team of engineers:{' '}
          {formatDecimal(effort.estimate_days)} engineer-days at 8 hours a day. The weeks are the
          plan's longest chain of dependent work.
        </li>
        <li>
          Elapsed time runs from the first commit on the main branch to the last, pauses included:
          waiting for usage limits to reset and handing the build over to another machine. Several
          agents often worked at once.
        </li>
        <li>
          The comparison is calendar time only: about {Math.round(effort.planned_weeks)} weeks, or{' '}
          {effort.planned_calendar_days} days, planned against the days elapsed, rounded down. It
          doesn't measure effort: hours of engineering are never set against hours on the clock.
        </li>
        <li>
          Lines of code leave out blank lines, comments, documentation, generated code, lockfiles
          and test data. Tests are counted by listing each suite, not by running it; browser tests
          count once for desktop and once for phone.
        </li>
      </ul>
      <p className="text-muted-foreground">
        Updated {formatDate(stats.generated_at)}, from commit {stats.commit}.
      </p>
    </section>
  )
}
