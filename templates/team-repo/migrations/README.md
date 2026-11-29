# Database changes (migrations)

Each file here is one change to your team's database: a new table, a new column, an index.
They run in number order, once each, before your app starts: on every deploy, and on your
laptop with `docker compose up`.

To change the database:

1. Add a file with the next number and a short name: `002_add_visit_page.sql`.
2. Write the SQL, for example `ALTER TABLE visits ADD COLUMN IF NOT EXISTS page text;`
3. Try it on your laptop: `docker compose up --build`.
4. Commit and push. The deploy runs it before the new version of your app starts.

Rules:

- Never edit or rename a file that has already run on the internet. Add a new one instead.
- Don't write `BEGIN` or `COMMIT`: each file already runs in its own transaction, so if
  anything fails, none of that file is kept and your previous version stays live.
- Your old version keeps running while the new one starts, so add things rather than
  renaming or removing them in the same deploy. Remove the old column in a later deploy.
- Tables go in the `public` schema. Your database user can't create databases, schemas,
  roles or extensions.
