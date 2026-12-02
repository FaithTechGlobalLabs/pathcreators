import type { InviteStatus } from './api'

type BadgeVariant = 'outline' | 'info' | 'success' | 'warning' | 'destructive'

/** What each invitation status looks like (GIT-05: not invited / pending / accepted). */
export const INVITE_STATUS: Record<
  InviteStatus,
  { label: string; variant: BadgeVariant; help: string }
> = {
  no_username: {
    label: 'No GitHub username yet',
    variant: 'outline',
    help: 'Invited automatically once they add their GitHub username in their intake.',
  },
  username_unconfirmed: {
    label: 'Username not confirmed',
    variant: 'outline',
    help: 'Invited automatically once they confirm their GitHub username in their intake.',
  },
  not_invited: {
    label: 'Not invited yet',
    variant: 'outline',
    help: 'Their invitation goes out within a minute.',
  },
  pending: {
    label: 'Invitation sent',
    variant: 'info',
    help: 'GitHub emailed them an invitation. They need to open it and accept it.',
  },
  accepted: { label: 'Joined', variant: 'success', help: '' },
  expired: {
    label: 'Invitation expired',
    variant: 'warning',
    help: 'GitHub invitations last 7 days. Send a new one.',
  },
  failed: { label: "Couldn't invite", variant: 'destructive', help: '' },
  removed_on_github: { label: 'Removed on GitHub', variant: 'destructive', help: '' },
  removing: { label: 'Leaving', variant: 'outline', help: 'Their access is being removed.' },
  account_gone: {
    label: 'GitHub account gone',
    variant: 'destructive',
    help: 'That GitHub account no longer exists. They need to add their current GitHub username in their intake.',
  },
}
