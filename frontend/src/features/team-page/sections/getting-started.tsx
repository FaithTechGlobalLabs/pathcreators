import type { TeamPageSection } from '../registry'

function GettingStarted() {
  return (
    <p>
      This is where your team will find everything it needs for the build night. More steps appear
      here as they are ready.
    </p>
  )
}

export const section: TeamPageSection = {
  id: 'getting-started',
  title: 'Getting started',
  order: 0,
  Component: GettingStarted,
}
