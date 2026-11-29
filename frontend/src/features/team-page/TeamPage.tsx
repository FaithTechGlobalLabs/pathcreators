import { useLocation, useParams } from 'react-router'

import { ApiError } from '../../app/auth/session'
import { Alert, AlertDescription, AlertTitle } from '../../components/ui/alert'
import { Button } from '../../components/ui/button'
import { errorMessage, useTeam, type TeamPageState } from '../teams/api'
import { TeamHeader } from './layout/TeamHeader'
import { teamPageSections, type TeamPageSection } from './registry'

/**
 * /teams/:teamId: the team's header, then every registered section (`sections/*.tsx`) in
 * order. Sections read the team themselves with `useTeam(teamId)` (one shared request).
 */
export function TeamPage({ sections = teamPageSections }: { sections?: TeamPageSection[] }) {
  const { teamId = '' } = useParams()
  const notice = (useLocation().state as TeamPageState | null)?.notice
  const team = useTeam(teamId)

  if (team.isPending) {
    return (
      <div className="space-y-4">
        <h1 className="text-2xl">Your team page</h1>
        <p role="status" className="text-muted-foreground">
          Loading your team…
        </p>
      </div>
    )
  }
  if (team.isError) {
    const missing = team.error instanceof ApiError && team.error.status === 404
    return (
      <div className="space-y-4">
        <h1 className="text-2xl">{missing ? "We can't find that team" : 'Your team page'}</h1>
        <Alert variant="destructive" role="alert">
          <AlertTitle>
            {missing
              ? 'It may have been withdrawn, or you may not be on it. Ask your team leader to invite you, using the email address you signed in with.'
              : errorMessage(team.error)}
          </AlertTitle>
          {!missing && (
            <AlertDescription>
              <div>
                <Button variant="outline" size="sm" onClick={() => void team.refetch()}>
                  Try again
                </Button>
              </div>
            </AlertDescription>
          )}
        </Alert>
      </div>
    )
  }

  return (
    <div className="space-y-8">
      <TeamHeader team={team.data} notice={notice} />
      {sections
        .filter((section) => section.visible?.(team.data) ?? true)
        .map(({ id, title, Component }) => (
          <section key={id} aria-labelledby={`section-${id}`} className="space-y-3">
            <h2 id={`section-${id}`} className="text-lg font-semibold">
              {title}
            </h2>
            <Component teamId={teamId} />
          </section>
        ))}
    </div>
  )
}
