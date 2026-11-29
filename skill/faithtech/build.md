# Stage 4: Build

**Goal:** the first screen from the design works on the builder's laptop. Then the next item,
the same way.

Read [environment.md](environment.md) first if you haven't: it has the commands and the rules
the deploy checks.

## First win: the starter app runs

Before changing anything, get the starter app running on their laptop, so they see that it
works and how to check their own changes. You run it in the background, so it doesn't block
the conversation:

```
docker compose up --build -d
```

Then they open <http://localhost:8080> and see the visitor counter. For a new builder, this is
the first thing to celebrate. The first run downloads a lot and can take several minutes. If
Docker isn't there or a port is taken, see
[environment.md](environment.md#run-it-on-your-laptop).

A good second win for a new builder: let them change one word in `app/page.html` themselves.
Refreshing isn't enough: the page is built into the app, so run
`docker compose up --build -d` again, then refresh. Every change works this way.

## Then, one small step at a time

A typical first feature (a list and a form that adds to it) goes in this order. Each step is
one change, shown working, before the next:

1. **The table.** A new migration file, `migrations/002_<what>.sql` (the next free number),
   with `CREATE TABLE IF NOT EXISTS ...`. Explain to a new builder: "This tells the database to
   make a place to keep the requests." Rules in
   [environment.md](environment.md#change-the-database-migrations).
2. **Show what's saved.** In `app/main.py`, read the rows with `connect()` from `app/db.py`
   and show them in `app/page.html` (it is filled in with `string.Template`, `$name`
   placeholders, so a literal `$` must be written `$$`, or the page breaks). Escape each value
   people typed with `html.escape`, then build the list's HTML; don't escape that HTML again
   (the starter's `home_page` escapes every value it substitutes). Say something kind when the
   list is empty.
3. **The form.** A `<form method="post">` in the page, and a `do_POST` in the `Handler` in
   `app/main.py` that saves it and redirects back (a `303` to `/`). Use query parameters
   (`con.run("INSERT ... VALUES (:text)", text=value)`), never string formatting, so what
   people type can't break the database. If what's posted is shown to others, add simple
   moderation in the same step: a size limit checked in the app (say 500 characters), a rate
   limit (say one post a minute from the same address, kept in memory; behind the platform the
   address is in `X-Forwarded-For`), no fields that invite sensitive data (full names, phone
   numbers, addresses), and a **Report** button that hides a post at once, so one unkind post
   doesn't stay up. Approve-before-show needs a team-only page: see
   [plan.md](plan.md#fits-the-platform).
4. **Try it.** `docker compose up --build -d` again, add a few entries, and look at them.
5. **A small test**, when it helps: `tests/` runs with `python -m unittest`.

Keep these working, or the deploy fails: the app listens on port 8080, `GET /healthz` answers
200, it writes files only to `/tmp`, and everything it needs is in `app/` or `migrations/`
(only those folders go into the live app) or `requirements.txt`.

After each step: say what changed **for the person it's for** ("Now Rana can see every request
the group has shared"), and for a new builder, check understanding with one short question.

## When to stop and save

As soon as something works and is a little better than before, it's time to commit and push
([ship.md](ship.md)). Small, frequent saves mean nothing gets lost and the team sees progress
live. Don't wait for "finished".

## For a new builder

- Explain each new word once: "A **migration** is a small file that changes the database, like
  adding a new table." "**Escaping** means treating what people type as plain text."
- Before each file change, say which file and why in one line, and wait for OK.
- If they want to try typing something themselves, guide them to the exact line.

## For an experienced builder

- Agree the approach in a line or two and build the whole feature, then show it. Point out the
  platform rules above once.

## Teammates

If someone else on the team is building too, pull their changes before starting a new step
(`git pull --rebase`), and keep to different files where possible. Pull just before adding a
migration, so you take the next free number. See
[ship.md](ship.md#when-teammates-pushed-too).
