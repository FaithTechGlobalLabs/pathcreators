# Accessibility audit: key flows (E11.S3)

**Story:** [E11.S3 Everyone can use it](../plan/epics/E11-one-place-to-start.md#e11s3--everyone-can-use-it) · **Requirement:** NFR-10 (WCAG 2.1 AA) · **Date:** 2026-11-30 · **Done by:** an AI agent, with no human tester available

This audit covers the flows a participant needs to take part: **sign in, join a team, fill the intake, and use the team page**. It also covers the **console overview** that event managers use. It says what was checked, what was found and fixed, and what a person still has to check with VoiceOver before go-live.

## How it was checked

No person and no real screen reader were available. Everything below was run as automated browser tests against the production build, with the API answered by the tests. The tests run in `just test` and fail if anything regresses.

| Check | Tool | Where |
| --- | --- | --- |
| Automated WCAG 2.1 A/AA rules plus axe best practices | axe-core 4.14 through `@axe-core/playwright` | [`a11y-flows.spec.ts`](../../frontend/e2e/a11y-flows.spec.ts), and the existing auth, teams, intake, team-page and console specs |
| Keyboard only | Playwright (Chromium) key presses: Tab, Shift+Tab, Enter, Space, arrows, Escape | [`keyboard.spec.ts`](../../frontend/e2e/keyboard.spec.ts) |
| What a screen reader gets | Chromium's accessibility tree: ARIA snapshots, accessible names and descriptions, roles, live regions | [`screen-reader.spec.ts`](../../frontend/e2e/screen-reader.spec.ts) |
| Reflow (1.4.10) | 320 × 640 viewport | `a11y-flows.spec.ts` › reflow at 320 pixels |
| Components and shell | vitest-axe and Testing Library | `src/components/ui/*.test.tsx`, `src/app/AppLayout.test.tsx` |

Every test runs in two Playwright projects: desktop (1440 × 900) and phone (390 × 844, touch). Themes differ by suite:

| Suite | Dark theme | Light theme | Projects |
| --- | --- | --- | --- |
| `a11y-flows.spec.ts`, axe on each state | yes | yes | desktop and phone |
| `a11y-flows.spec.ts`, reflow at 320 px | | yes | desktop project only (it sets its own 320 × 640 viewport) |
| `keyboard.spec.ts`, every Tab stop on each key page | yes | yes | desktop and phone |
| `keyboard.spec.ts`, whole flows by keyboard | sign-in, intake (leader, then builder), dialog | join, button order, signed-out redirect | desktop and phone (the phone-menu test runs on phone only, dark) |
| `screen-reader.spec.ts` | names, landmarks and headings on each key page; intake; team page | sign-in; join; console | desktop and phone |

The mocks in [`e2e/key-flows.ts`](../../frontend/e2e/key-flows.ts) keep state, so one test can go through a whole flow. For example, it can sign in with a wrong code and then the right one and land on the page it asked for, or save every intake step and then see the review.

### What the tests check

- **axe finds nothing.** The tests scan each state, not only each page at rest: sign-in with each error and after "Send a new email"; join with the invite, with a refusal (team full), with no invite, and after joining; the intake with each step's error showing, a failed save, an unsupported laptop and the review; the team page with a confirmation dialog open; and the console sorted, filtered to nothing, and with a team's Manage dialog open.
- **Keyboard:** sign-in, join and the whole intake are completed with keys only. The intake runs twice: as a team leader (7 steps, with the project summary) and as a builder (6 steps). On every key page, in both themes, every Tab stop must show a focus indicator on screen. The test compares the focused element with an unfocused copy of it, and passes only if focus adds an outline or ring in a solid colour with at least 3:1 contrast against the background behind it (WCAG 2.4.7, measured as 2.4.11 and 1.4.11 ask). A date field's calendar button, which Chrome draws itself, is checked from screenshots instead: focused, against focus moved on. The tab order must end instead of looping inside the page, the skip link comes first and lands in `main`, and the first Tab after it stays in the content. Dialogs take focus, keep it while open and give it back to their trigger on Escape. Buttons appear on screen in Tab order. On a phone, the menu comes right after the menu button in the tab order. After a failure (sign-in busy, team full, removal refused), focus stays on the button that was pressed. A signed-out link to the intake lands on sign-in with the skip link as the first Tab stop.
- **Screen reader:** on every key page, every reachable control has an accessible name. There is one banner, one main navigation and one `main` holding the only `h1`, and the heading outline never skips a level. The tab's title is the page's name. ARIA snapshots pin what is read on sign-in, join and an intake step. Errors are alerts tied to their field (`aria-describedby`, `aria-invalid`). Saves, filters ("Showing 2 of 6 teams.") and new pages are announced in live regions. A new page is announced once, by its loaded name, even when its data takes 2.5 seconds. After a move, an ARIA snapshot of `main` reads the page's name only as its heading, and the announcement has been cleared from the banner. The console table has column headers, row headers and `aria-sort`.

## Findings

axe reported **no violations** in any state, before or after the fixes. Every finding below came from the keyboard and screen-reader checks, which axe can't do.

| # | Finding | WCAG | Where | Status |
| --- | --- | --- | --- | --- |
| F-01 | Every tab was titled "PathCreators", whatever the page. | 2.4.2 (A) | shell | **Fixed** |
| F-02 | After following a link, focus stayed on the old link or fell to `<body>`, and nothing told a screen reader that the page had changed. | 2.4.3 (A), 4.1.3 (AA) | shell | **Fixed.** The first fix had three faults, found in review and fixed: a page slower than 300 ms was announced by its loading heading; the announcement stayed inside `main`, before the h1, so reading the page said the name twice, and the same name twice in a row was never re-announced; and a sign-in redirect on opening a link moved focus, so the skip link was no longer the first stop. |
| F-03 | A field error appeared only through `aria-describedby`. If focus was already in the field (type, then press Enter), the error was never read out: the sign-in email and code, the GitHub username, and the intake's length limits. | 3.3.1 (A), 4.1.3 (AA) | `FormField` | **Fixed** |
| F-04 | On phones the menu opened below the theme switch and the menu button, but came before them in the page. Tab from the menu button skipped the open menu. | 2.4.3 (A) | shell | **Fixed** |
| F-05 | Dialog buttons and the intake's Back / Save were stacked in reverse on phones (the action on top), while Tab went to Cancel / Back first. | 2.4.3 (A), 1.3.2 (A) | `DialogFooter`, intake | **Fixed** |
| F-06 | Buttons disabled while saving dropped focus to the page. After a failed save, a keyboard or screen-reader user started again from the top. | 2.4.3 (A) | intake, `ConfirmDialog` | **Fixed** |
| F-07 | The calendar button inside date-and-time fields (console audit log) shows Chrome's own blue ring, not the brand one. A CSS rule meant to give it the brand ring had no effect and was removed. The browser's ring passes the screenshot check (3:1 against the unfocused pixels) in both themes. | 2.4.7 (AA) | theme | **Accepted** (browser ring) |
| F-08 | **Join page and team confirm dialogs:** "Join team" and the dialogs' confirm buttons (remove, leave, replace link) were `disabled` while working, so a refusal (for example, team full) dropped focus to the page. | 2.4.3 (A) | `features/teams/JoinPage.tsx`, `features/teams/ConfirmDialog.tsx` | **Fixed** (scope extended for this fix): they use `busy` |
| F-11 | **Sign-in:** "Email me a code", "Sign in", "Send a new email" and the developer sign-in were `disabled` while working. A failed "Send a new email" dropped focus to the page. | 2.4.3 (A) | `features/auth/SignInPage.tsx` | **Fixed** (scope extended for this fix): they use `busy` |
| F-09 | The red (destructive) button's hover colour was reported at 4.21:1 in the dark theme (comment in `teams.spec.ts`, and three CI failures of `a11y.spec.ts` › "an open dialog"). That figure is the dialog's fade-in frame: the button at about 85 % opacity over the dark overlay, scanned before the fade finished on a busy CI machine. Settled, the old hover was 4.74:1. | 1.4.3 (AA) | `Button`, tests | **Fixed:** the dark hover now lightens (6.3:1 painted; axe, which ignores the brightness filter, sees 5.6:1), the light hover is 5.6:1; the shared axe `scan()` waits for animations to finish; a new test hovers the default, secondary and destructive buttons inside a dialog in both themes |
| F-10 | Sign-in's "We sent a new email." and "You've signed out." appear as `role=status` boxes inserted together with their text. Some screen readers don't read a live region that arrives already filled. | 4.1.3 (AA) | `features/auth/SignInPage.tsx` | **Open:** check in the VoiceOver pass. The fix, if needed, is `role="alert"`, or a status region that is always on the page. |
| F-12 | A field error is `role="alert"` (F-03). Where a page also moves focus to that field, a screen reader may read the error twice: once as the alert, once as the field's description. Sign-in only moves focus when it isn't already in the field, so this is rare on the key flows. | 4.1.3 (AA) | `FormField` | **Accepted for now:** an alert is the only form that is reliably read when focus is already in the field, which is the common case here. Check in the VoiceOver pass; if the repeat is a problem, a page that moves focus can skip the alert. |

### The fixes

All the fixes are in shared code, so every screen that uses it gets them, not only the key flows.

- **`RouteAnnouncer`** (`src/app/RouteAnnouncer.tsx`, in the shell) does three things. It keeps the tab's title as "*the page's h1* · PathCreators", updating it as data loads. After the person moves to another path, it moves focus to `main`, unless the page has already put focus somewhere in its content. And it says the new page's name once the page has loaded: the heading has not changed for 400 ms and no request is still loading, at most 5 seconds. Its live region is in the banner, not in `main`, and is emptied 1.5 seconds after speaking, so the same name twice in a row is still announced. Opening the app is not a move, and nor is a redirect before the person has pressed a key or the pointer, such as a signed-out link sent to sign-in. Changes to only the query or the hash, such as an intake step or a team-page section, are left to the page, which already moves focus itself.
- **`FormField`** errors are `role="alert"`. An always-present `aria-live` region was tried first and dropped: Radix's modal `hideOthers` keeps live regions out of `aria-hidden`, which changed what is hidden behind dialogs.
- **`Button busy`** looks disabled and ignores presses, including a form's Enter key, but keeps focus. The intake steps, the GitHub check, both confirm dialogs, sign-in and the join page use it.
- **`DialogFooter`** and the intake buttons stack in Tab order on phones.
- **The shell header:** on phones, the theme switch and the menu button come before the menu in the page. On wider screens, a second theme switch, shown only there, comes after the navigation, so the tab order matches what is on screen at both sizes.

Also in this branch, carried over from the earlier agent's handover commit: the console overview's **Design usage** column now shows real data from the design gateway, with a progress bar named "*Team* design usage: *n*%" and "Not measured" for screen readers when there is no data yet. It is covered by `team-overview.test.tsx`.

## What a person must still check (go-live)

A browser's accessibility tree is what VoiceOver reads, but it is not VoiceOver. **No VoiceOver pass has been done.** Before go-live, a person must do one; it is a go-live item. It takes about an hour.

**Setup:** a local stack with dev sign-in (`PATHCREATORS_AUTH_DEV_LOGIN_ENABLED=true just up`, see [auth.md](../engineering/auth.md)), or staging. Use a team with an open intake. Turn on VoiceOver with Cmd+F5 and use Safari on macOS. Then repeat on an iPhone with VoiceOver, in Safari.

1. **Sign in.** Leave the email empty and press Enter. You should hear the error. Then sign in with a wrong code and with the right one. On arrival you should hear the page's name ("Lamplight").
2. **Join** from an invite link. Join a full team: you should hear the refusal, and focus should stay on "Join team". Then join for real: you should hear the team page's name and "You've joined the team."
3. **The intake, keyboard only, with VoiceOver** (this is the story's demo). Go through all the steps. Check that each step's heading is read when you get to it. Check that radio groups read their question, and that arrow keys move between options. Check that the checkboxes, the laptop warning, the GitHub "doesn't exist" error and the "GitHub found …" status are read out, and that the review reads each answer with its "Change" button.
4. **Team page.** Use the VoiceOver rotor's headings and landmarks lists: the sections should be listed by name. Follow "Start your intake" from the checklist. Open and cancel a confirmation dialog.
5. **Console overview** (as an event manager). Move through the table by row and by column. Sort a column: you should hear the new sort order. Tick "Only teams that need attention": you should hear "Showing *n* of *m* teams."
6. **Listen for F-10 and F-12.** After "Send a new email" and after signing out, check whether the message is read. On any form error, note whether it is read twice.

Write the results in this file, as a new section with the date and who checked. Anything that fails becomes a fix before go-live.

Not covered by this audit, and worth a look in the same session: Windows High Contrast (forced colours), NVDA or JAWS on Windows, browser zoom at 200 % with large text settings, text spacing (1.4.12), and voice control (Voice Control on macOS: say a button's visible label).

## How to run the checks

```sh
just frontend::e2e e2e/a11y-flows.spec.ts e2e/keyboard.spec.ts e2e/screen-reader.spec.ts
```

They also run in `just test`. The first run needs the Chromium download: `just frontend::setup-e2e`.
