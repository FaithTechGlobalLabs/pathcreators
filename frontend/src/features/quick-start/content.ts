/**
 * The quick-start on the team page (E11.S1, TBX-03): what each tool is for, for someone who has
 * never built. FaithTech can edit this file freely: change the text between the quotes, add or
 * remove a tool, keep the field names. Written to docs/brand/voice-and-copy.md §3, "the purpose
 * pattern": what it is (one sentence, no jargon), why you'd use it tonight, what to do now.
 *
 * `doNow` is for builders (people building with Claude Code on their laptop); `doNowParticipant`,
 * if given, is for everyone else; `doNowLeader`, if given, is for the team leader;
 * `doNowUnavailable`, if given, while the tool isn't switched on. `section` is the team-page
 * section to link to (its id in
 * `team-page/sections/*.tsx`); the link only shows when that section is on the reader's page.
 */

export interface QuickStartTool {
  id: string
  name: string
  what: string
  why: string
  doNow: string
  doNowParticipant?: string
  doNowLeader?: string
  /** What to do now while this tool isn't switched on for the team (the page knows which). */
  doNowUnavailable?: string
  section?: string
}

export interface QuickStartContent {
  intro: string
  whatLabel: string
  whyLabel: string
  doNowLabel: string
  tools: QuickStartTool[]
  closing: string
}

export const quickStart: QuickStartContent = {
  intro:
    'New to building? You don’t need to know any of this already. Here is what each tool is for, and why your team uses it tonight.',
  whatLabel: 'What it is',
  whyLabel: 'Why',
  doNowLabel: 'Now',
  tools: [
    {
      id: 'creator',
      name: 'Creator (runs Claude Code)',
      what: 'Runs Claude, your AI pair-builder, on your laptop. You chat with Claude in plain words, and it writes, runs and explains code.',
      why: 'So your team can turn its idea into a working app tonight, even if nobody has coded before.',
      doNow:
        'Install Creator: copy one line into your terminal, the text window where you type commands.',
      doNowParticipant:
        'Your builders run it on their laptops. Sit with them, share ideas and test what it makes.',
      section: 'install-claude',
    },
    {
      id: 'repository',
      name: 'Your team’s repository (on GitHub)',
      what: 'Your team’s shared folder for code, with a history of every change.',
      why: 'So everyone’s work is saved in one place and nothing gets lost.',
      doNow: 'Accept the GitHub invite in your email, or use the link on this page.',
      doNowParticipant:
        'Nothing to do. Your team leader creates it, and your builders save their work there.',
      doNowLeader: 'Create it once your team is approved: one click, and everyone is invited.',
      section: 'repository',
    },
    {
      id: 'app',
      name: 'Your live app',
      what: 'Your app on the internet, with its own web address.',
      why: 'So you can share what you built and show it to people tonight.',
      doNow:
        'When something works, push it to main: that sends your saved changes to the team’s main copy, which is the one that goes live. Creator can do it for you. Your app updates a few minutes later.',
      doNowParticipant: 'Open it on your phone and try it. Tell your builders what feels wrong.',
      section: 'deployments',
    },
    {
      id: 'database',
      name: 'Your database',
      what: 'Where your app keeps its information, like the prayer requests people send.',
      why: 'So what people type into your app is still there tomorrow.',
      doNow:
        'Nothing to set up. We make it for your team once your team is approved, and connect it to your live app. Ask Creator to save things, and it uses it.',
      doNowParticipant:
        'Nothing to do. We make it for your team once your team is approved, and connect it to your live app.',
    },
    {
      id: 'miro',
      name: 'Miro (your team board)',
      what: 'A shared whiteboard for sticky notes and sketches.',
      why: 'To agree on who you’re building for, the idea and the first screen before anyone writes code.',
      doNow: 'Open your team board and add a sticky note.',
      section: 'miro-board',
    },
    {
      id: 'inspiration',
      name: 'Design inspiration',
      what: 'A library of real app screens from well-known apps.',
      why: 'To see how others designed the same kind of screen before you design yours.',
      doNow: 'Search for a screen like the one you want to make, such as “sign up”.',
      doNowUnavailable:
        'Nothing yet: it isn’t switched on for your team. Sketch your first screen on your team board.',
      section: 'inspiration',
    },
    {
      id: 'ai-budget',
      name: 'Your AI budget',
      what: 'How much of FaithTech’s shared AI time your team can use tonight.',
      why: 'It’s shared fairly, so every team gets enough.',
      doNow: 'Nothing to do. Check it on this page any time.',
      section: 'ai-budget',
    },
    {
      id: 'help',
      name: 'Getting help',
      what: 'A way to reach your event’s organisers from this page.',
      why: 'Getting stuck is normal. Someone can look at your team’s setup and help you move on.',
      doNow: 'Press Get help and say what you were trying to do.',
      section: 'get-help',
    },
  ],
  closing:
    'It’s fine not to know how any of this works yet. If something doesn’t make sense, ask your team or press Get help.',
}
