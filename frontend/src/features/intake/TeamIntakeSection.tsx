import { Link } from 'react-router'

import { cn } from '../../components/cn'
import { Badge } from '../../components/ui/badge'
import { buttonVariants } from '../../components/ui/button-variants'
import { SkeletonText } from '../../components/ui/skeleton'
import type { Team } from '../teams/api'
import { linkClass } from '../teams/format'
import { errorMessage, useMyIntake, useProject, type MyIntake } from './api'
import { DeviceFlag } from './DeviceFlag'
import { STATUS_LABELS, STATUS_VARIANTS } from './labels'

/**
 * The intake on the team page: the project summary for everyone, and your own intake status
 * with a link to the wizard. Everyone's status is in the members table ("Your team", audit
 * E-12), with their answers a click away, so it isn't listed a second time here.
 */
export function TeamIntakeSection({ team }: { team: Team }) {
  const onTeam = team.my_role !== 'viewer'
  return (
    <div className="grid gap-3 [&>*]:rounded-lg [&>*]:border [&>*]:bg-card [&>*]:p-5">
      <ProjectSummary team={team} />
      {onTeam && <MyIntakeStatus teamId={team.id} />}
    </div>
  )
}

const intakeUrl = (teamId: string, step?: string) =>
  `/teams/${teamId}/intake${step ? `?step=${step}` : ''}`

function ProjectSummary({ team }: { team: Team }) {
  const project = useProject(team.id)
  return (
    <div className="grid content-start gap-2" data-testid="project-summary">
      <h3 className="type-h4">What your team plans to build</h3>
      {project.isPending && (
        <div aria-busy="true">
          <span role="status" className="sr-only">
            Loading your project summary…
          </span>
          <SkeletonText lines={2} />
        </div>
      )}
      {project.isError && (
        <p className="text-destructive-subtle-foreground">{errorMessage(project.error)}</p>
      )}
      {project.data &&
        (project.data.summary ? (
          <p className="break-words whitespace-pre-line">{project.data.summary}</p>
        ) : (
          <p className="text-muted-foreground">
            {project.data.can_edit
              ? 'Add a few sentences about who your app is for and what it will help them do. Your team and the event managers will see it.'
              : 'Your team leader hasn’t added a project summary yet.'}
          </p>
        ))}
      {project.data?.can_edit && (
        <p>
          <Link to={intakeUrl(team.id, 'project')} className={linkClass}>
            {project.data.summary ? 'Change the project summary' : 'Add a project summary'}
          </Link>
        </p>
      )}
    </div>
  )
}

function nextAction(intake: MyIntake): string {
  if (!intake.editable) return 'See your answers'
  if (intake.status === 'not_started') return 'Start your intake'
  if (intake.status === 'in_progress') return 'Finish your intake'
  return 'Change your answers'
}

function MyIntakeStatus({ teamId }: { teamId: string }) {
  const intake = useMyIntake(teamId)
  if (intake.isPending) return null
  if (intake.isError) {
    return <p className="text-destructive-subtle-foreground">{errorMessage(intake.error)}</p>
  }
  const mine = intake.data
  return (
    <div className="grid content-start gap-3" data-testid="my-intake">
      <div className="flex flex-wrap items-center gap-3">
        <h3 className="type-h4">Your intake</h3>
        <Badge variant={STATUS_VARIANTS[mine.status]}>{STATUS_LABELS[mine.status]}</Badge>
      </div>
      <p className="text-muted-foreground">
        {mine.status === 'complete'
          ? 'Thank you. Your team and the event managers know what you’re bringing.'
          : 'A few short questions about your experience, what you’d like to do and your laptop. It takes about 3 minutes.'}
      </p>
      <DeviceFlag device={mine.answers.device} isBuilder={mine.is_builder} />
      <Link
        to={intakeUrl(teamId)}
        className={cn(
          buttonVariants({ variant: mine.status === 'complete' ? 'outline' : 'default' }),
          'w-full max-sm:h-11 sm:w-fit',
        )}
      >
        {nextAction(mine)}
      </Link>
    </div>
  )
}
