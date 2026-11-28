import { consolePanels, type ConsolePanel } from './registry'

export function Console({ panels = consolePanels }: { panels?: ConsolePanel[] }) {
  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold">Event console</h1>
      <div className="grid gap-4 md:grid-cols-2">
        {panels.map(({ id, title, Component }) => (
          <section
            key={id}
            aria-labelledby={`panel-${id}`}
            className="rounded-lg border bg-card p-4 text-card-foreground"
          >
            <h2 id={`panel-${id}`} className="mb-2 font-semibold">
              {title}
            </h2>
            <Component />
          </section>
        ))}
      </div>
    </div>
  )
}
