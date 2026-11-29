# Stage 4: Build

**Goal:** the first screen from the design works on the builder's laptop. Then the next item,
the same way.

Read [environment.md](environment.md) first if you haven't: it has the commands and the rules
the deploy checks.

## First win: the starter app runs

Before changing anything, get the starter app running on their laptop, so they see that it
works and how to check their own changes:

```
docker compose up --build
```

Then they open <http://localhost:8080> and see the visitor counter. For a new builder, this is
the first thing to celebrate. If Docker isn't there or a port is taken, see
[environment.md](environment.md#run-it-on-your-laptop).

A good second win for a new builder: let them change one word in `app/page.html` themselves,
refresh, and see it.

## Then, one small step at a time

A typical first feature (a list and a form that adds to it) goes in this order. Each step is
one change, shown working, before the next:

1. **The table.** A new migration file, `migrations/002_<what>.sql` (the next free number),
   with `CREATE TABLE IF NOT EXISTS ...`. Explain to a new builder: "This tells the database to
   make a place to keep the requests." Rules in
   [environment.md](environment.md#change-the-database-migrations).
2. **Show what's saved.** In `app/main.py`, read the rows with `connect()` from `app/db.py`
   and show them in `app/page.html` (it is filled in with `string.Template`, `$name`
   placeholders). Escape anything people typed with `html.escape`, as the starter does.
3. **The form.** A `<form method="post">` in the page, and a `do_POST` in the `Handler` in
   `app/main.py` that saves it and redirects back (a `303` to `/`). Use query parameters
   (`con.run("INSERT ... VALUES (:text)", text=value)`), never string formatting, so what
   people type can't break the database.
4. **Try it.** Restart `docker compose up --build`, add a few entries, and look at them.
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
(`git pull --rebase`), and keep to different files where possible. See
[ship.md](ship.md#when-teammates-pushed-too).
