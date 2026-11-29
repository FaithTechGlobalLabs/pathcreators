import { cn } from '../../components/cn'
import { ConsoleLayout } from './layout/ConsoleLayout'
import { consolePanels, type ConsolePanel } from './registry'

/** The event manager console: the overview for the chosen event, then every panel. */
export function Console({ panels = consolePanels }: { panels?: ConsolePanel[] }) {
  const overview = panels.filter((p) => p.area === 'overview')
  const rest = panels.filter((p) => p.area !== 'overview')
  return (
    <ConsoleLayout>
      {overview.map(({ id, title, Component }) => (
        <section
          key={id}
          aria-labelledby={`panel-${id}`}
          className="rounded-lg border bg-card p-4 text-card-foreground sm:p-6"
        >
          <h2 id={`panel-${id}`} className="mb-4 text-xl font-semibold">
            {title}
          </h2>
          <Component />
        </section>
      ))}
      <div className="grid gap-4 md:grid-cols-2">
        {rest.map(({ id, title, wide, Component }) => (
          <section
            key={id}
            aria-labelledby={`panel-${id}`}
            className={cn(
              'rounded-lg border bg-card p-4 text-card-foreground',
              wide && 'md:col-span-2',
            )}
          >
            <h2 id={`panel-${id}`} className="mb-2 font-semibold">
              {title}
            </h2>
            <Component />
          </section>
        ))}
      </div>
    </ConsoleLayout>
  )
}
