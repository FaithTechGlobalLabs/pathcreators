import { useReadiness } from '../../readiness/api'
import { useTeamRepository } from '../../team-repo/api'
import type { Team } from '../../teams/api'
import { roleOf } from '../layout/arrange'
import { useAIUsage, useTeamDeployments, useTeamWindow } from '../sections/_status-api'
import { decideNextStep } from './next-step'
import { NextStepCard } from './NextStepCard'
import { StatusStrip } from './StatusStrip'

/**
 * The top of the Overview tab: ONE next step that reflects the real state (a failed deploy
 * beats a finished checklist, audit T-01), then the team at a glance. Every query here is the
 * same one the sections below use, so the overview costs no extra request.
 */
export function TeamOverview({ team }: { team: Team }) {
  const approved = team.status === 'approved'
  const member = team.my_role !== 'viewer' && team.status !== 'withdrawn'
  const readiness = useReadiness(team.id, member)
  const deploys = useTeamDeployments(team.id, approved)
  const usage = useAIUsage(team.id, approved)
  const access = useTeamWindow(team.id, approved && team.my_role !== 'viewer')
  const repository = useTeamRepository(team.id, approved)

  const step = decideNextStep({
    team,
    role: roleOf(team),
    readiness: readiness.data,
    deploys: deploys.data,
    usage: usage.data,
    window: access.data,
  })
  // A checklist that can't load (an error, or not a member) shouldn't leave a placeholder.
  const shown = step === undefined && !readiness.isPending ? null : step

  return (
    <div className="grid gap-6">
      {shown !== null && <NextStepCard step={shown} />}
      {/* Before approval there is no app, AI or window yet, and the checklist below says the
          rest: the strip would only repeat it. */}
      {approved && (
        <StatusStrip
          data={{
            team,
            deploys: { data: deploys.data, isPending: deploys.isPending, enabled: true },
            usage: { data: usage.data, isPending: usage.isPending, enabled: true },
            window: {
              data: access.data,
              isPending: access.isPending,
              enabled: team.my_role !== 'viewer',
            },
            readiness: { data: readiness.data, isPending: readiness.isPending, enabled: member },
            repository: repository.data,
          }}
        />
      )}
    </div>
  )
}
