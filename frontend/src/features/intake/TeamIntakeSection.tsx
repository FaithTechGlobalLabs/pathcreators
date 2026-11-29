import { ChevronRightIcon, LockIcon } from 'lucide-react'
import { Link } from 'react-router'

import { cn } from '../../components/cn'
import { Alert, AlertTitle } from '../../components/ui/alert'
import { Badge } from '../../components/ui/badge'
import { buttonVariants } from '../../components/ui/button-variants'
import { focusRing } from '../../components/ui/styles'
import type { Team } from '../teams/api'
import { linkClass } from '../teams/format'
import {
  errorMessage,
  useMyIntake,
  useProject,
  useTeamIntakes,
  type MemberIntake,
  type MyIntake,
} from './api'
import { isFlagged } from './device'
import { DeviceFlag } from './DeviceFlag'
import { roleLabels, skillLabel, STATUS_LABELS, STATUS_VARIANTS } from './labels'

/**
 * The intake on the team page: the project summary for everyone, your own intake status with a
 * link to the wizard, and, for the leader and event managers, every member's status and answers.
 */
export function TeamIntakeSection({ team }: { team: Team }) {
  const onTeam = team.my_role !== 'viewer'
  // An event manager who is also on the team gets the manager view (the API says so).
  const mine = useMyIntake(team.id, onTeam)
  const seesEveryone =
    team.my_role === 'leader' || team.my_role === 'viewer' || mine.data?.viewer === 'manager'
  return (
    <div className="space-y-6">
      <ProjectSummary team={team} />
      {onTeam && <MyIntakeStatus teamId={team.id} />}
      {seesEveryone && <TeamStatus teamId={team.id} />}
    </div>
  )
}

const intakeUrl = (teamId: string, step?: string) =>
  `/teams/${teamId}/intake${step ? `?step=${step}` : ''}`

function ProjectSummary({ team }: { team: Team }) {
  const project = useProject(team.id)
  return (
    <div className="space-y-2" data-testid="project-summary">
      <h3 className="font-semibold">What your team plans to build</h3>
      {project.isPending && (
        <p role="status" className="text-muted-foreground">
          Loading…
        </p>
      )}
      {project.isError && <p className="text-destructive">{errorMessage(project.error)}</p>}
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
    return <p className="text-destructive">{errorMessage(intake.error)}</p>
  }
  const mine = intake.data
  return (
    <div className="space-y-3" data-testid="my-intake">
      <div className="flex flex-wrap items-center gap-3">
        <h3 className="font-semibold">Your intake</h3>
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
          'w-full sm:w-auto',
        )}
      >
        {nextAction(mine)}
      </Link>
    </div>
  )
}

function TeamStatus({ teamId }: { teamId: string }) {
  const intakes = useTeamIntakes(teamId, true)
  if (intakes.isPending) {
    return (
      <p role="status" className="text-muted-foreground">
        Loading your team’s intake…
      </p>
    )
  }
  if (intakes.isError) {
    return (
      <Alert variant="destructive" role="alert">
        <AlertTitle>{errorMessage(intakes.error)}</AlertTitle>
      </Alert>
    )
  }
  const { members, counts, needs_visible: needsVisible, team_open: teamOpen } = intakes.data
  return (
    <div className="space-y-3" data-testid="team-intake-status">
      <h3 className="font-semibold">Everyone’s intake</h3>
      <p>
        {counts.complete} of {members.length} done
        {counts.device_flags > 0 &&
          ` · ${String(counts.device_flags)} ${counts.device_flags === 1 ? 'laptop needs' : 'laptops need'} a plan`}
      </p>
      <p className="flex items-start gap-2 text-sm text-muted-foreground">
        <LockIcon className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
        {teamOpen
          ? 'Support needs are private: only the member, the team leader and the event managers can see them.'
          : needsVisible
            ? 'Support needs are private. This team is no longer taking part, so only the member and the event managers can see them.'
            : 'Support needs are private. Your team is no longer taking part, so only the event managers can see them.'}
      </p>
      <ul className="grid gap-3" aria-label="Intake status">
        {members.map((member) => (
          <MemberRow key={member.user_id} member={member} />
        ))}
      </ul>
    </div>
  )
}

function MemberRow({ member }: { member: MemberIntake }) {
  const { answers } = member
  const flagged = isFlagged(answers.device)
  return (
    <li className="rounded-lg border bg-card">
      <details className="group">
        <summary
          className={cn(
            'flex min-h-11 cursor-pointer list-none flex-wrap items-center gap-2 rounded-lg p-4',
            focusRing,
          )}
        >
          <ChevronRightIcon
            className="size-4 shrink-0 transition-transform group-open:rotate-90"
            aria-hidden="true"
          />
          <span className="font-medium">{member.display_name}</span>
          <Badge variant={STATUS_VARIANTS[member.status]}>{STATUS_LABELS[member.status]}</Badge>
          {member.is_builder && <Badge variant="outline">Builder</Badge>}
          {member.attention.includes('github_username') && (
            <Badge variant="info">GitHub not verified</Badge>
          )}
          {flagged && (
            <Badge variant="warning">
              {answers.device?.support === 'unsupported' ? 'Laptop not supported' : 'Check laptop'}
            </Badge>
          )}
        </summary>
        <dl className="grid gap-3 border-t p-4 text-sm sm:grid-cols-2">
          <Answer label="Experience" value={skillLabel(answers.skill_level)} />
          <Answer label="Would like to work on" value={roleLabels(answers.roles).join(', ')} />
          <Answer label="Laptop" value={answers.device?.label} />
          <Answer
            label="GitHub username"
            value={
              answers.github
                ? answers.github.verified
                  ? answers.github.username
                  : `${answers.github.username} (not verified yet)`
                : member.is_builder
                  ? null
                  : 'Skipped'
            }
          />
          <Answer
            label="Support needs"
            value={
              answers.needs_hidden ? 'Only the event managers can see this now' : answers.needs
            }
            wide
          />
        </dl>
      </details>
    </li>
  )
}

function Answer({
  label,
  value,
  wide = false,
}: {
  label: string
  value: string | null | undefined
  wide?: boolean
}) {
  return (
    <div className={cn('grid gap-1', wide && 'sm:col-span-2')}>
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="break-words whitespace-pre-line">{value || 'Not answered yet'}</dd>
    </div>
  )
}
