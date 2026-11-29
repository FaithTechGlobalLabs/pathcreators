# Stage 2: Plan

**Goal:** the one thing the app must do tonight, then the next two or three in order, written
under "What will it do?" in `docs/PLAN.md`. Everything else goes on a "later" list.

## Steps

1. **Ask what would help that person most tonight.** Use their purpose sentence: "If Rana could
   do only one thing with it tonight, what would help her most?"
2. **Make it small.** One screen or one flow that works end to end beats five that half-work.
   A good first item fits in about an hour of building. If it doesn't, split it.
3. **Order the next few.** Two or three more items, smallest and most useful first.
4. **Park the rest.** Add a short "Later" list at the end of "What will it do?" so ideas aren't
   lost and nobody feels shut down.
5. **Check the time.** `/team-status` shows the time left tonight. Leave the last 30 minutes for
   saving, putting it live and showing it.
6. **Write it in `docs/PLAN.md`** in their words, and record any choice under "What we decided"
   with the reason ("Sign-in can wait: we only show first names, and no contact details").
7. **Celebrate briefly**, then go to design.

## For a new builder

- Explain what a "smallest useful version" is: the simplest thing that already helps someone.
  "We can always add more once it's live."
- Keep the first item to something the starter app can grow into: a page that shows a list,
  and a form that adds to it, saved in the team's database. That shape fits most ideas.
- Ask them to read the plan back and say what they'll build first. That's the understanding
  check.

## For an experienced builder

- Agree the first slice and the order in a few lines. Point out anything the platform makes
  hard tonight (see "Fits the platform" below).

## Fits the platform

The team's app is a small Python web app with its own PostgreSQL database, live at one web
address. Plan around that:

- Good tonight: pages, forms, lists, saving and showing data, simple search, a page per item.
- Needs care: sign-in (keep it simple or skip it tonight), file uploads (the app can only write
  to `/tmp`, which is wiped on restart: store small things in the database instead), sending
  email or calling other services (needs keys, which must never be in the code: ask the event
  manager with `/help-me` first).
- **The live app is public**: anyone with the link can open it. If it holds anything personal
  (prayer requests, health, addresses, children), plan for that tonight: names optional or
  first names only, no contact details on screen, and a line on the page saying who can see
  what. If it must be private tonight, ask the event manager (`/help-me`).
- **A public form gets spam and unkind posts.** Plan simple moderation with the form (see
  [build.md](build.md#then-one-small-step-at-a-time)): a size limit, a rate limit, no fields
  for sensitive data, and a way to keep a post from showing. Approving each post before it
  shows needs a page only the team can open, which needs a key that can't go in the code: ask
  the event manager (`/help-me`) before planning on it.
- Not tonight: anything that needs a second server, a mobile app store, or payments.

For an experienced builder who wants their own stack: other Python packages are fine, pinned in
`requirements.txt` (the image is Alpine Linux, so prefer pure-Python packages). Keep
`python -m app.main` starting the server on port 8080 with `/healthz`, and the team's
PostgreSQL for data (not SQLite: files outside `/tmp` can't be written, and `/tmp` is wiped).
A JavaScript build step (React, npm) means changing the `Dockerfile`; plain HTML with a little
JavaScript fits tonight better.
