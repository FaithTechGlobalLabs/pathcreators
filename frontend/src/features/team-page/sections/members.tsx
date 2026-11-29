import { useState } from 'react'
import { useNavigate } from 'react-router'

import { Badge } from '../../../components/ui/badge'
import { Checkbox } from '../../../components/ui/checkbox'
import { Label } from '../../../components/ui/label'
import {
  errorMessage,
  freshJoinLinkQueryKey,
  invitesQueryKey,
  makeLeader,
  MY_TEAMS_QUERY_KEY,
  OPEN_EVENTS_QUERY_KEY,
  removeMember,
  setBuilder,
  useTeam,
  type FreshJoinLink,
  type Member,
  type Team,
} from '../../teams/api'
import { ConfirmDialog } from '../../teams/ConfirmDialog'
import { useTeamUpdate } from '../../teams/useTeamUpdate'
import type { TeamPageSection, TeamPageSectionProps } from '../registry'

/** Who is on the team, who leads it, and who builds (REG-03, REG-05). */
function Members({ teamId }: TeamPageSectionProps) {
  const team = useTeam(teamId).data
  const [problem, setProblem] = useState<string | null>(null)
  if (!team) return null
  if (team.members.length === 0) {
    return <p className="text-muted-foreground">Nobody is on this team.</p>
  }
  const builders = team.members.filter((m) => m.is_builder).length
  return (
    <div className="space-y-4">
      <p className="text-muted-foreground">
        Builders use Claude Code on their own laptop. Participants use the team page, Miro and
        design inspiration. Everyone can change their own choice until the event starts; the team
        leader can change anyone's.
      </p>
      <p>
        {team.members.length} of {team.event.max_team_size} people · {builders}{' '}
        {builders === 1 ? 'builder' : 'builders'}
      </p>
      {problem && (
        <p role="alert" className="text-sm font-medium text-destructive">
          {problem}
        </p>
      )}
      <ul className="grid gap-3" aria-label="Team members">
        {team.members.map((member) => (
          <MemberRow key={member.user_id} team={team} member={member} onProblem={setProblem} />
        ))}
      </ul>
    </div>
  )
}

function MemberRow({
  team,
  member,
  onProblem,
}: {
  team: Team
  member: Member
  onProblem: (message: string | null) => void
}) {
  const { client, stored, refresh } = useTeamUpdate(team.id)
  const navigate = useNavigate()
  const [saving, setSaving] = useState(false)
  const isMe = member.user_id === team.my_user_id
  const isLeader = member.role === 'leader'
  const leaderCanChange = team.permissions.manage && team.permissions.changes_open
  const canFlag = isMe ? team.permissions.edit_own_flag : leaderCanChange
  const checkboxId = `builder-${member.user_id}`

  const toggle = async (next: boolean) => {
    setSaving(true)
    onProblem(null)
    try {
      stored(await setBuilder(client, team.id, member.user_id, next))
    } catch (error) {
      onProblem(errorMessage(error))
    } finally {
      setSaving(false)
    }
  }

  return (
    <li className="grid gap-3 rounded-lg border bg-card p-4 sm:grid-cols-[1fr_auto] sm:items-center">
      <div className="grid gap-2">
        <p className="font-medium">
          {member.display_name}
          {isMe && <span className="font-normal text-muted-foreground"> (you)</span>}
        </p>
        <div className="flex flex-wrap gap-2">
          {isLeader && <Badge>Team leader</Badge>}
          <Badge variant={member.is_builder ? 'info' : 'outline'}>
            {member.is_builder ? 'Builder' : 'Participant'}
          </Badge>
        </div>
        {canFlag && (
          <div className="flex items-center gap-3">
            <Checkbox
              id={checkboxId}
              checked={member.is_builder}
              disabled={saving}
              onCheckedChange={(v) => void toggle(v === true)}
            />
            <Label htmlFor={checkboxId}>
              {isMe
                ? "I'll build with Claude Code"
                : `${member.display_name} will build with Claude Code`}
            </Label>
          </div>
        )}
      </div>
      <div className="flex flex-wrap gap-2">
        {leaderCanChange && !isMe && (
          <ConfirmDialog
            trigger="Make leader"
            triggerLabel={`Make leader: ${member.display_name}`}
            title={`Make ${member.display_name} the team leader?`}
            description="They'll invite people, manage the team and can withdraw it. You stay on the team as a member."
            confirmLabel="Make leader"
            pendingLabel="Handing over…"
            onConfirm={async () => {
              stored(await makeLeader(client, team.id, member.user_id))
            }}
          />
        )}
        {leaderCanChange && !isMe && !isLeader && (
          <ConfirmDialog
            trigger="Remove"
            triggerLabel={`Remove ${member.display_name}`}
            title={`Remove ${member.display_name} from the team?`}
            description="They'll lose access to the team page. If your team has a join link, we'll replace it so they can't use it to come back. You can invite them again later."
            confirmLabel="Remove"
            pendingLabel="Removing…"
            destructive
            onConfirm={async () => {
              const removed = await removeMember(client, team.id, member.user_id)
              if (removed.join_link) {
                client.setQueryData<FreshJoinLink>(freshJoinLinkQueryKey(team.id), {
                  link: removed.join_link,
                  reason: 'member_removed',
                })
              }
              void client.invalidateQueries({ queryKey: invitesQueryKey(team.id) })
              refresh()
            }}
          />
        )}
        {isMe && team.permissions.leave && (
          <ConfirmDialog
            trigger="Leave team"
            title="Leave this team?"
            description="You'll lose access to the team page. To come back, ask the team leader to invite you again."
            confirmLabel="Leave team"
            pendingLabel="Leaving…"
            destructive
            onConfirm={async () => {
              await removeMember(client, team.id, member.user_id)
              // Not refetched: you can't see the team any more.
              void client.invalidateQueries({ queryKey: MY_TEAMS_QUERY_KEY })
              void client.invalidateQueries({ queryKey: OPEN_EVENTS_QUERY_KEY })
              void navigate('/teams')
            }}
          />
        )}
      </div>
    </li>
  )
}

export const section: TeamPageSection = {
  id: 'members',
  title: 'Your team',
  linkLabel: 'Go to your team',
  order: 10,
  group: 'team',
  Component: Members,
}
