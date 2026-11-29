-- The table behind the visitor counter on the home page (app/main.py).
--
-- This is a migration: one change to the database, run once, before the app starts.
-- To change the database later, add a new file with the next number, for example
-- 002_add_visit_page.sql. Never edit this file once it has run on the internet.
CREATE TABLE IF NOT EXISTS visits (
    id bigserial PRIMARY KEY,
    at timestamptz NOT NULL DEFAULT now()
);
