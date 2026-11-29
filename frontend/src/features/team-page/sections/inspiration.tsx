import type { TeamPageSection } from '../registry'

/**
 * Design inspiration (TBX-01): a placeholder until the design gateway (E10) is built. E10
 * replaces this file with the real section; until then it says what is coming, honestly.
 */
function Inspiration() {
  return (
    <div className="space-y-2">
      <p>
        Soon you’ll be able to look through real app screens from well-known apps, here and in
        Creator, to see how others designed the same kind of screen before you design yours.
      </p>
      <p className="text-muted-foreground">
        It isn’t switched on yet. Until then, sketch your first screen together on your team board.
      </p>
    </div>
  )
}

export const section: TeamPageSection = {
  id: 'inspiration',
  title: 'Design inspiration',
  linkLabel: 'Go to Design inspiration',
  order: 20,
  group: 'ideas',
  Component: Inspiration,
  visible: (team) => team.status !== 'withdrawn',
}
