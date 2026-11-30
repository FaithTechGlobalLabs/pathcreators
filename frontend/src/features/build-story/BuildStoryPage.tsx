import './build-story.css'

import { useRef, type ReactNode } from 'react'

import { cn } from '../../components/cn'
import { CodeByLanguage, TestsPanel } from './CodeAndTests'
import { CountUp } from './CountUp'
import { Credits } from './Credits'
import {
  buildStats,
  credits as defaultCredits,
  formatCount,
  formatDate,
  formatDecimal,
  formatDays,
  formatSpeedup,
  humanHours,
  plural,
  type BuildStats,
  type Credit,
} from './data'
import { EffortComparison } from './EffortComparison'
import { delay, useReveal } from './motion'
import { scrub, useScrollScenes } from './scenes'

/**
 * "How this was built" (/how-this-was-built, public, no sign-in): how much was built, how well
 * it's tested, and the plan's estimate against the real time, all from the bundled
 * build-stats.json. Marketing, not docs: numbers only, no plan or story text.
 *
 * Motion (build-story.css, scenes.ts): the hero rises in on load, then every section is a
 * scene that moves with the scroll and back. With reduced motion everything is still and in
 * its final state.
 */
export function BuildStoryPage({
  stats = buildStats,
  credits = defaultCredits,
}: {
  stats?: BuildStats
  credits?: Credit[]
}) {
  const { effort, delivery } = stats
  const root = useRef<HTMLDivElement>(null)
  const motion = useScrollScenes(root)
  return (
    <div ref={root} data-motion={motion} className="build-story space-y-20 pb-8 sm:space-y-28">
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

/** The hero's stagger on load, in ms: headline, then the line under it, then the numbers. */
const HERO_STEP = 90
const STAT_STEP = 110
/** Scrolling away, each tile rises a little faster than the one before it. */
const TILE_DEPTHS = [1, 1.3, 1.6, 1.9]

function Hero({ stats }: { stats: BuildStats }) {
  const { effort, code, tests, delivery } = stats
  const weeks = Math.round(effort.planned_weeks)
  const reveal = useReveal<HTMLElement>({ rootMargin: '0px' })
  const statsAt = HERO_STEP * 2
  const countAt = (index: number) => statsAt + 120 + index * STAT_STEP
  const storiesOf = (value: number) =>
    `${formatCount(value)} of ${formatCount(delivery.stories_total)}`
  // On load: the headline, its line and the tiles rise in turn (`bs-item`, `data-reveal`).
  // Scrolling away (scene `page`): the headline shrinks and fades, the tiles rise past it,
  // each at its own speed, and the dot grid drifts. The two never move the same element.
  return (
    <section
      {...reveal}
      data-scene="page"
      aria-labelledby="build-story-title"
      className="bs-group bs-hero relative isolate -mx-4 flex min-h-[calc(100svh-6rem)] flex-col justify-center border-y px-4 py-12 sm:mx-0 sm:rounded-lg sm:border sm:px-10 sm:py-16 lg:px-14 lg:py-20"
    >
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 -z-10 overflow-hidden sm:rounded-lg"
      >
        <div
          className="build-story-grid bs-scrub bs-a-drift absolute inset-x-0 top-0 -bottom-[20vh]"
          style={scrub(0, 1)}
        />
      </div>
      <div className="bs-item">
        <h1
          id="build-story-title"
          className="bs-scrub bs-a-headline max-w-4xl origin-top-left text-4xl leading-display sm:text-5xl lg:text-6xl"
          style={scrub(0, 0.8)}
        >
          <span className="block">
            Planned for {weeks} {plural(weeks, 'week', 'weeks')}.
          </span>{' '}
          <span className="block">Built in {formatDays(effort.elapsed_days)}.</span>
        </h1>
      </div>
      <div className="bs-item mt-6" style={delay(HERO_STEP)}>
        <p className="bs-scrub bs-a-lede max-w-2xl text-lg" style={scrub(0, 0.6)}>
          PathCreators was built by AI agents working in parallel under human direction, in{' '}
          {formatDays(effort.elapsed_days)} from the first commit to the last. Every number on this
          page is counted from the code, its tests and its history.
        </p>
      </div>

      {/* The tiles rise in together on load and count up one after another. */}
      <dl
        className="bs-item mt-10 grid grid-cols-2 gap-2 sm:gap-3 lg:grid-cols-4"
        style={delay(statsAt)}
      >
        <Stat
          label="lines of code"
          depth={TILE_DEPTHS[0]}
          value={<CountUp value={code.total_lines} delay={countAt(0)} />}
        />
        <Stat
          label="automated tests"
          depth={TILE_DEPTHS[1]}
          value={<CountUp value={tests.total} delay={countAt(1)} />}
        />
        <Stat
          label="user stories delivered"
          depth={TILE_DEPTHS[2]}
          value={
            <CountUp value={delivery.stories_delivered} format={storiesOf} delay={countAt(2)} />
          }
        />
        {effort.calendar_speedup !== null ? (
          <Stat
            label="sooner than planned (calendar time)"
            depth={TILE_DEPTHS[3]}
            value={
              <CountUp value={effort.calendar_speedup} format={formatSpeedup} delay={countAt(3)} />
            }
            highlight
          />
        ) : (
          <Stat
            label="commits"
            depth={TILE_DEPTHS[3]}
            value={<CountUp value={delivery.commits} delay={countAt(3)} />}
          />
        )}
      </dl>
    </section>
  )
}

function Stat({
  label,
  value,
  depth = 1,
  highlight = false,
}: {
  label: string
  value: ReactNode
  depth?: number
  highlight?: boolean
}) {
  return (
    <div
      className={cn(
        'bs-scrub bs-a-tile flex flex-col gap-1 border p-4 sm:p-6',
        highlight ? 'bs-shine border-primary bg-primary text-primary-foreground' : 'bg-background',
      )}
      style={scrub(0, 1, { '--depth': depth })}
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
    <section
      data-scene="cover"
      aria-labelledby="along-title"
      className="bs-scrub bs-a-rise space-y-8"
      style={scrub(0, 0.25)}
    >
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
    <section
      data-scene="cover"
      aria-labelledby="about-title"
      className="bs-scrub bs-a-rise max-w-3xl space-y-4 border-t pt-8 text-sm"
      style={scrub(0, 0.25)}
    >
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
