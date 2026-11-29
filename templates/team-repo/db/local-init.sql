-- Your laptop's database, set up like your team's database on the internet (docker compose
-- runs this once, when the database is first created). The app connects as "app", which, like
-- your team's user on the internet, may only work inside its own database: create and change
-- tables in the "public" schema, but not create databases, schemas, roles or extensions. So a
-- migration that works here works on the internet too.
CREATE ROLE app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE CONNECTION LIMIT 3;
ALTER ROLE app SET statement_timeout = '30s';
ALTER ROLE app SET idle_in_transaction_session_timeout = '60s';
CREATE DATABASE app;
REVOKE ALL ON DATABASE app FROM PUBLIC;
GRANT CONNECT, TEMPORARY ON DATABASE app TO app;
\connect app
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE, CREATE ON SCHEMA public TO app;
