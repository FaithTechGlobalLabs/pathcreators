# Protocol: real dry runs with builders (go-live item)

> The two walkthroughs in this folder were written by the PathCreators team, because nobody
> could be contacted during the build (ADR-011). Before the first event, the skill is tried
> with real people. This is how. It completes E09.S2's first acceptance criterion ("dry runs
> with one new and one experienced builder are completed and the skill revised").

## Who

| Session | Builder | Why |
| --- | --- | --- |
| 1 | **A new builder**: has never written code, would come to a build night, ideally from a church or ministry with a real need. Not on the PathCreators team, not a developer's partner who has watched over their shoulder. | The skill is written for Maya. If it works for her, it works. |
| 2 | **An experienced developer**: writes code at work, has used an AI coding tool, not involved in building PathCreators. | Checks the skill gets out of the way, and that the platform facts hold for someone who will push on them. |
| Optional 3 | A builder with **some experience** (a bootcamp, a no-code tool, school). | The middle column of the skill's level table has had no walkthrough. |

Also in the room: one **facilitator** (runs the session, speaks only when the protocol says)
and one **note-taker**. Neither helps the builder unless they are stuck for 5 minutes or ask
to stop. Ideally someone from FaithTech watches one session.

## Setup

- A real event in **local staging** (or the first pilot's staging), with a team for the
  builder, a team repository made from the template, and the FaithTech plugin at the version
  under test (`creator doctor` shows it on the "FaithTech skill" line).
- The builder's **own laptop**, as on a build night, set up the way the event's instructions
  say. Don't pre-install anything the instructions don't ask for: what's missing is a finding.
- The real AI gateway with a test AI budget, so the session is the real model, not a script.
- A prompt card: "You have about 90 minutes. Build the first small piece of your idea and put
  it live. Talk out loud as you go." The new builder brings their own idea; if they have none,
  offer "a prayer-request page for your church" and say it's fine to change it.
- Ask both builders to hit at least one problem. If none happens naturally by 60 minutes, the
  facilitator asks them to try a migration that adds a required column to a table that has
  rows (the failed-migration case), or to paste a fake key such as `sk_test_` plus random
  characters into a file and push (the failed-deploy case). Never a real key.

## Consent and recording

Read this to the builder before anything is recorded, and get a yes in writing (an email or a
signed sheet is enough):

> We'd like to record this session to improve how Claude guides people at FaithTech build
> nights. We'll record your screen and your voice, and keep the conversation with Claude. We
> won't record your face unless you agree. Only the PathCreators team and FaithTech will see
> it. We'll use it to change the guide, and quote it only without your name.
>
> What you type to Claude, and what it answers, goes through PathCreators' AI gateway to an
> outside AI provider (Anthropic, which makes Claude), which processes it to answer you, under
> its own terms. So don't type anything you wouldn't want to leave this room.
>
> We keep the recording and the conversation for 90 days after today, then delete them, or
> sooner if you ask. You can stop at any time, skip anything, or ask us to delete it
> afterwards, with no reason needed. Is that OK?

- Record the screen and audio, not the face, unless they agree to it separately.
- The idea may be personal (a family illness, a church's pastoral need). Don't put real
  prayer requests or real people's details in the app during the session: test entries only.
  If the builder types something personal, offer to delete it and leave it out of the notes.
- Keep recordings and the Claude transcript in the team's private storage, never in a
  repository. Note the deletion date (90 days after the session) on each file, and delete both
  on that date. The written findings keep no names and no quotes that identify the builder.
- The AI provider is the one the event's gateway uses. If it isn't Anthropic, say its name
  in the consent text instead.
- Children: builders are adults (18+). Don't run this with minors.

## What to observe

The note-taker writes down the time and what happened, against each stage:

| Watch for | Notes |
| --- | --- |
| Did the skill load? When? | First Claude reply after the welcome. If not, which words did the builder use? (F01) |
| Time to first win | From the first prompt to the starter app running on the laptop. |
| Time to first live change | From the first prompt to "Your app is live". |
| Every confusion | The builder's exact words, and what Claude said just before. |
| Jargon the builder heard | Any word on the voice guide's avoid list, or unexplained the first time. |
| Repeated questions | Claude asking something the builder already answered. |
| Permission prompts | Did the builder understand them? Did they choose the option Claude suggested? (F08) |
| Waiting | Any stretch over a minute where nothing happens and nobody knows why. |
| Failures | What broke, what Claude said (three parts?), how long until fixed, did the builder stay calm. |
| Stuck moments | What the builder said, what Claude did, whether they kept going. |
| Purpose thread | Each time Claude connected the work to the person it's for. Too often, too rare, felt right? |
| Faith language | Where it appeared. Did it feel natural or forced? |
| Platform facts | Anything Claude said about the template, database or deploy that turned out wrong. |
| Hand-offs | Did Claude suggest `/help-me`? Was it the right moment? |

## What to measure

| Measure | How | Target for go-live |
| --- | --- | --- |
| First win | Minutes to the starter app running | 15 minutes or less (new builder, Docker already installed) |
| First live change | Minutes to the first change live | 60 minutes or less (new builder); 30 (experienced) |
| Unaided recovery | Failures fixed without the facilitator stepping in | All of them, with `/help-me` allowed |
| Wrong facts | Claude instructions that didn't match the template | Zero |
| Understanding | After the session, the new builder explains in their own words: what a commit is, what happens when they push to `main`, where their data is kept | All three in their words |
| Felt | "How did it feel?" 1 to 5 for: I knew what was happening; I felt it was my app; I'd come to a build night again | 4 or more on each |
| Purpose | "Who is your app for, and what changes for them?" | Answered in one sentence without looking |

## Afterwards

1. A 10-minute talk with the builder: what was hardest, what surprised them, one thing to
   change. Thank them.
2. Within two days, the facilitator writes each finding in the same form as the walkthroughs
   in this folder (kind, what happened, fix) and adds the changes to the
   [CHANGELOG](README.md#changelog).
3. Revise the skill, bump the plugin version, run `just test`, pin the next event to the new
   version.
4. Share the findings (not the recording) with FaithTech alongside the review pack.

The dry runs are done when both sessions have run, each finding is fixed or deliberately left,
and the CHANGELOG says which.
