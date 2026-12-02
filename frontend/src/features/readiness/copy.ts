/**
 * The words on the readiness checklist (E11.S1, TBX-05). FaithTech can edit this file freely:
 * change the text between the quotes, keep the keys. Written to docs/brand/voice-and-copy.md:
 * plain words, one next step, kind when something is wrong, no blame.
 *
 * Each item has a title, the section of the team page it links to, and one sentence per reason
 * (the API says which reason applies). A sentence can differ for the team leader or for a
 * participant (someone who doesn't build with Claude Code); `text` is used otherwise.
 */
import type { Environment, ItemKey, ItemStatus, Reason } from './api'

export interface Sentence {
  text: string
  /** For the team leader, if different. */
  leader?: string
  /** For a participant, if different. */
  participant?: string
  /** Link to this section instead of the item's own. */
  section?: string
  /** The link's words, verb first ("Start your intake"). Without it: "Go to <section>". */
  action?: string
  /** The link's words for the team leader, if different. */
  leaderAction?: string
}

export interface ItemCopy {
  title: string
  /** The team-page section with the button for this step (its id in `sections/*.tsx`). */
  section: string
  reasons: Partial<Record<Reason, Sentence>>
}

export const CHECKLIST_COPY = {
  intro:
    'Here is what you still need to do before the build night. It updates by itself as things happen.',
  nextStep: 'Your next step',
  nothingToDo: 'Nothing for you to do right now.',
  allDone: 'You’re all set.',
  allDoneBody: 'Your app is live. Take a moment: who will this help?',
  /** Under the folded checklist when every item is done (says nothing about the app: the
   * "Your next step" card above says whether it is live right now). */
  allDoneList: 'Everything on your list is done. It opens again if something needs you.',
  environment: 'Hosting space and database',
  error: 'We couldn’t load your checklist.',
  membersOnly: 'Only the team’s members have a checklist.',
  eventEnded:
    'Tonight’s event has ended. Your code is safe in your team’s repository and on your laptop.',
}

/** The sentence for any item that wasn't done when the event ended. */
export const EVENT_ENDED: Sentence = { text: 'The event has ended.' }

export const STATUS_LABELS: Record<ItemStatus, string> = {
  done: 'Done',
  todo: 'To do',
  waiting: 'Waiting',
  problem: 'Needs attention',
}

export const ENVIRONMENT_LABELS: Record<Environment, string> = {
  not_approved: 'Set up after your team is approved',
  waiting: 'Starting soon',
  setting_up: 'Being set up now',
  ready: 'Ready',
  problem: 'Something went wrong. Your event manager can see it and will sort it out.',
  closed: 'Closed: the event has ended',
}

export const ITEMS: Record<ItemKey, ItemCopy> = {
  intake: {
    title: 'Your intake',
    section: 'intake',
    reasons: {
      not_started: {
        text: 'Answer a few short questions about your experience and your laptop. It takes about 3 minutes.',
        action: 'Start your intake',
      },
      in_progress: {
        text: 'You’ve started. Finish the last few questions so your team knows what you’re bringing.',
        action: 'Finish your intake',
      },
      complete: { text: 'Your team knows what you’re bringing.' },
    },
  },
  github: {
    title: 'Your GitHub username',
    section: 'intake',
    reasons: {
      missing: {
        text: 'Add your GitHub username in your intake. GitHub is where your team’s code is saved.',
        action: 'Add your GitHub username',
      },
      unverified: {
        text: 'We couldn’t confirm your GitHub username yet. Check the spelling in your intake.',
        action: 'Check your GitHub username',
      },
      verified: { text: 'GitHub knows who you are.' },
    },
  },
  repository: {
    title: 'Your team’s repository',
    section: 'repository',
    reasons: {
      not_approved: {
        text: 'Your team needs to be approved first. Your event manager looks at every team before the event.',
      },
      waiting_for_environment: {
        text: 'We’re setting up your team’s hosting space and database. The repository comes next.',
      },
      can_create: {
        text: 'Your team leader creates it next. You don’t need to do anything.',
        leader:
          'Create your team’s repository: one shared place where everyone’s code is saved, so nobody’s work gets lost.',
        leaderAction: 'Create your repository',
      },
      creating: { text: 'Creating your repository. This usually takes under a minute.' },
      failed: {
        text: 'Creating the repository didn’t work. Your team leader can try again.',
        leader: 'We couldn’t create your repository. Your team’s details are saved. Try again.',
        leaderAction: 'Try creating it again',
      },
      ready: { text: 'Your team has one shared place for its code.' },
    },
  },
  invite: {
    title: 'Your GitHub invitation',
    section: 'builder-repo',
    reasons: {
      no_repository: {
        text: 'GitHub emails you an invitation as soon as your team’s repository exists.',
      },
      needs_github: {
        text: 'Your invitation goes out once GitHub has confirmed your username.',
        section: 'intake',
      },
      not_invited: { text: 'Your invitation goes out within a minute.' },
      pending: {
        text: 'GitHub emailed you an invitation. Accept it, so you can save your work to the team.',
        action: 'Accept your invitation',
      },
      expired: {
        text: 'Your invitation expired. Send yourself a new one.',
        action: 'Get a new invitation',
      },
      failed: {
        text: 'We couldn’t send your invitation. Send yourself a new one.',
        action: 'Get a new invitation',
      },
      removed_on_github: {
        text: 'You were taken off the repository on GitHub. Send yourself a new invitation.',
        action: 'Get a new invitation',
      },
      account_gone: {
        text: 'We can’t find that GitHub account any more. Add the username you use now in your intake.',
        section: 'intake',
        action: 'Update your GitHub username',
      },
      resend_limit: {
        text: 'You need a new invitation, and you’ve used today’s. Ask your team leader to help you get in.',
        section: 'members',
      },
      removing: { text: 'You’re leaving this team, so your access is being removed.' },
      accepted: { text: 'You can save your work to the team.' },
    },
  },
  creator: {
    title: 'Creator on your laptop',
    section: 'install-claude',
    reasons: {
      not_approved: {
        text: 'You can install Creator now. Signing in works once your team is approved.',
      },
      not_signed_in: {
        text: 'Install Creator and sign in: copy one line into your terminal. Creator runs Claude Code.',
        action: 'Install Creator',
      },
      signed_in: { text: 'Creator is signed in to your team on your laptop.' },
    },
  },
  deploy: {
    title: 'Your app goes live',
    section: 'deployments',
    reasons: {
      not_approved: {
        text: 'Once your team is approved and has its repository, your app can go live.',
      },
      no_repository: { text: 'Your app can go live once your team’s repository is ready.' },
      no_address: { text: 'We’re setting up your app’s web address.' },
      never_deployed: {
        text: 'Push your work to main: that sends your saved changes to the team’s main copy, the one that goes live. Creator can do it for you. Your app goes live a few minutes later.',
        participant: 'Your builders put the app live when there’s something to show.',
      },
      deploying: { text: 'Your app is going live now. This takes a few minutes.' },
      failed: {
        text: 'Your latest change didn’t go live. Open the run to see what went wrong.',
        action: 'See what went wrong',
        participant: 'The last try to put the app live didn’t work. Your builders can fix it.',
      },
      live: { text: 'Your app is live. Anyone with the link can open it.' },
    },
  },
}

export interface Said {
  text: string
  section: string
  /** The link's words, or undefined for "Go to <section>". */
  action?: string
}

/** The sentence and the section for one item, for this person. */
export function sentenceFor(
  key: ItemKey,
  reason: Reason,
  who: { isLeader: boolean; isBuilder: boolean },
): Said {
  const item = ITEMS[key]
  const sentence = reason === 'event_ended' ? EVENT_ENDED : item.reasons[reason]
  if (!sentence) return { text: '', section: item.section }
  const text =
    (who.isLeader ? sentence.leader : undefined) ??
    (!who.isBuilder ? sentence.participant : undefined) ??
    sentence.text
  const action = (who.isLeader ? sentence.leaderAction : undefined) ?? sentence.action
  return { text, section: sentence.section ?? item.section, action }
}
