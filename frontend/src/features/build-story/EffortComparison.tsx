import { cn } from '../../components/cn'
import { focusRing } from '../../components/ui/styles'
import { Bar } from './Bar'
import { formatCount, formatDays, formatDecimal, formatSpeedup, type BuildStats } from './data'
import { scrub } from './scenes'

/**
 * The plan against the clock. The bars compare CALENDAR time only (the plan's weeks against
 * the days elapsed), drawn to scale; effort hours are never divided by clock hours. Every bar
 * has its meaning written beside it, which is the chart's text alternative.
 *
 * A pinned scene: the section holds still for one screen of scrolling while the plan's bar
 * draws across, then the tiny bar for the real time appears, then "≈60×" grows in and
 * settles. Scrolling back plays it backwards. Only the stage pins; the spacer after it is the
 * scroll it plays over.
 */
export function EffortComparison({
  effort,
  humanHours,
}: {
  effort: BuildStats['effort']
  humanHours: number | null
}) {
  const weeks = Math.round(effort.planned_weeks)
  return (
    <section
      data-scene="contain"
      id="effort"
      aria-labelledby="effort-title"
      className="bs-pin scroll-mt-8"
    >
      <div data-stage className="bs-stage space-y-8">
        <div className="max-w-2xl space-y-3">
          <h2 id="effort-title" className="text-3xl sm:text-4xl">
            The plan against the clock
          </h2>
          <p className="text-lg text-muted-foreground">
            The plan estimated the work for a team of engineers. This is how long it took, by the
            calendar, with AI agents doing the building.
          </p>
        </div>

        <figure aria-labelledby="effort-caption" className="space-y-6">
          <figcaption id="effort-caption" className="sr-only">
            Calendar time, drawn to scale: about {weeks} weeks ({effort.planned_calendar_days} days)
            planned against {formatDays(effort.elapsed_days)} elapsed.
          </figcaption>
          <ul className="space-y-7">
            <li data-testid="effort-estimate" className="space-y-2">
              <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
                <span className="font-medium">Estimated in the plan</span>
                <span className="font-display text-2xl">
                  {formatCount(effort.estimate_hours)} engineer-hours
                </span>
              </div>
              <Bar
                value={effort.planned_calendar_days}
                max={effort.planned_calendar_days}
                className="bg-muted-foreground"
                motion={{ from: 0.04, to: 0.4 }}
              />
              <p className="text-sm text-muted-foreground">
                ≈{weeks} weeks for a team of engineers
              </p>
            </li>
            <li data-testid="effort-built" className="space-y-2">
              <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
                <span className="font-medium">Built</span>
                <span className="font-display text-2xl">
                  {formatDays(effort.elapsed_days)} elapsed
                </span>
              </div>
              <Bar
                value={effort.elapsed_days}
                max={effort.planned_calendar_days}
                className="bg-chart-1"
                motion={{ from: 0.44, to: 0.56, effect: 'pop' }}
              />
              <p className="text-sm text-muted-foreground">
                AI agents working in parallel under human direction, including pauses for usage
                limits and a machine handover
              </p>
            </li>
            {humanHours !== null && (
              <li data-testid="effort-human" className="space-y-1 border-t pt-6">
                <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
                  <span className="font-medium">Human hours (brainstorm + direction)</span>
                  <span className="font-display text-2xl">{formatDecimal(humanHours)} hours</span>
                </div>
                <p className="text-sm text-muted-foreground">As entered by the people involved</p>
              </li>
            )}
          </ul>
        </figure>

        {effort.calendar_speedup !== null && (
          <div className="flex flex-col gap-2 border-t pt-6 sm:flex-row sm:items-baseline sm:gap-6">
            <p
              className="bs-scrub bs-a-zoom origin-bottom-left font-display text-5xl leading-display sm:text-6xl"
              style={scrub(0.6, 0.86)}
            >
              {formatSpeedup(effort.calendar_speedup)}
            </p>
            <p className="max-w-xl text-muted-foreground">
              <span className="text-foreground">sooner than planned (calendar time)</span>: about{' '}
              {weeks} weeks, or {effort.planned_calendar_days} days, planned against{' '}
              {formatDays(effort.elapsed_days)} elapsed.
            </p>
          </div>
        )}

        {humanHours === null && (
          <p className="text-sm text-muted-foreground">
            People's own hours aren't counted here yet.{' '}
            <a
              href="#credits"
              className={cn('rounded-sm text-link underline underline-offset-4', focusRing)}
            >
              See who did what, from the first idea on
            </a>
            .
          </p>
        )}
      </div>
      <div aria-hidden="true" className="bs-pin-spacer" />
    </section>
  )
}
