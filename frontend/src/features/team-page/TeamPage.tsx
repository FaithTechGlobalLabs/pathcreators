import { useParams } from 'react-router'

import { teamPageSections, type TeamPageSection } from './registry'

export function TeamPage({ sections = teamPageSections }: { sections?: TeamPageSection[] }) {
  const { teamId = '' } = useParams()
  return (
    <div className="space-y-8">
      <h1 className="text-2xl font-semibold">Your team page</h1>
      {sections.map(({ id, title, Component }) => (
        <section key={id} aria-labelledby={`section-${id}`} className="space-y-2">
          <h2 id={`section-${id}`} className="text-lg font-semibold">
            {title}
          </h2>
          <Component teamId={teamId} />
        </section>
      ))}
    </div>
  )
}
