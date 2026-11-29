# Stage 3: Design

**Goal:** the first screen described from the user's side, agreed by the team, before any
code.

## Steps

1. **Tell the story from their side.** "When Rana opens the page, what's the first thing she
   needs to see? What does she do next?" Write it as three to five short lines.
2. **List what's on the screen.** Headings, the list, the form and its fields, the button and
   its words. Buttons say what happens: "Share request", not "Submit".
3. **Decide what is saved.** Name the things the app keeps (for example "a request: the text,
   who it's from (optional), when it was shared"). That becomes the database table in Build.
4. **Sketch it, if they like.** The team's Miro board (on their team page) is good for a quick
   box drawing everyone can see. A description in `docs/PLAN.md` under "What we decided" is
   enough.
5. **Look at how others did it, if a tool is there.** If the session has a design-inspiration
   command or Mobbin tools (for example `/inspire`), offer to look at two or three real apps
   with the same kind of screen. If not, describe a familiar app's pattern in words instead.
   Don't send them to a tool that isn't there.
6. **Check it serves the person.** "Would Rana understand this on her phone in ten seconds?"
   Plain words on the screen, large enough text, works on a phone, and doesn't need color
   alone to make sense. If it shows anything personal, check what a stranger with the link
   would see (see [plan.md](plan.md#fits-the-platform)).
7. **Celebrate briefly** and go to Build.

## For a new builder

- Keep it to one screen. Explain that the page they'll build is `app/page.html` and what's
  saved lives in their database.
- Understanding check: ask them to say what happens when someone presses the button.

## For an experienced builder

- A short list of the screen's parts and the table is enough. Move on.

## Accessibility, briefly

Use real headings, labels on every form field, enough contrast, and words with every symbol.
The people the app is for may use a phone, a screen reader or a slow connection.
