---
name: inspire
description: Design inspiration from real apps through the PathCreators design gateway (Mobbin), for a screen or flow such as onboarding, sign up or a donation form, with suggestions for applying it to the team's screens. Use when the builder types /inspire or asks for design examples or inspiration.
argument-hint: <screen or flow, e.g. onboarding>
allowed-tools: mcp__pathcreators__search_screens, mcp__pathcreators__search_flows, mcp__pathcreators__team_profile
---

# Design inspiration

The builder wants to see how real apps handle: **$ARGUMENTS**

If that is empty, ask one question ("Which screen or step are you designing? For example
onboarding, sign up, or a donation form.") and stop there.

1. **Know their app first.** Read `docs/PLAN.md` (who it is for, the one thing it must do
   tonight) and glance at `app/page.html`. Don't run anything. With no plan yet,
   `team_profile` says what the team is building and who is on it.
2. **Search once or twice, no more.** Each search uses one of the team's design searches.
   - A journey over several steps (onboarding, sign up, checkout, donating): call
     `search_flows` with the topic, then `search_screens` with the topic and `limit` 4.
   - One screen (a form, a list, an empty state, a profile): `search_screens` only.
   Keep the query to a few words in English. Use `web` unless the team builds for iOS.
3. **Show the best three to five**, one line each: the title, the app, the one idea worth
   taking ("one question per screen", "a progress bar with three dots"), and its Mobbin link.
4. **Suggest how to apply it to their app**: two or three concrete changes to their screen,
   told from the side of the person it is for ("Rana sees one question at a time…"), naming
   the file (`app/page.html`). Then offer the first one: "Shall I add this to the page?" and
   wait for a yes.
5. **Inspiration only.** Describe and adapt the ideas. Never copy these apps' images, logos or
   words into the team's app, and don't download the images.

If a search doesn't work, say so plainly with one next step:

- no design tools in this session: "Run `creator setup` in a terminal, then start Creator
  again", and describe a familiar app's pattern in words meanwhile;
- "design quota reached": pass the message on (it says who to ask) and describe a familiar
  pattern in words instead;
- not signed in: "Run `creator login` in a terminal."

For an experienced builder: just the picks and the suggestions, briefly.
