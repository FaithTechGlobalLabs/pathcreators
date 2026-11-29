-- One team's database and role on the shared teams server (DATA-01, D-08).
-- Run by the orchestrator as the server's admin (teams_admin here, doadmin on DigitalOcean),
-- with psql variables: role, db, password, conn_limit. Idempotent: re-running converges.
-- Fed through stdin, so the password never appears on a command line.
--
-- The platform admin owns the database; the team role only connects and owns what it
-- creates in the public schema. So the team cannot ALTER DATABASE (for instance to lift the
-- read-only setting the size job applies).
\set ON_ERROR_STOP on

SELECT format('CREATE ROLE %I LOGIN', :'role')
 WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'role') \gexec

-- A plain login role: no superuser, no role or DB creation, a hard cap on connections.
ALTER ROLE :"role" WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS
  CONNECTION LIMIT :conn_limit PASSWORD :'password';
ALTER ROLE :"role" SET statement_timeout = '30s';
ALTER ROLE :"role" SET idle_in_transaction_session_timeout = '60s';

SELECT format('CREATE DATABASE %I', :'db')
 WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = :'db') \gexec

-- Only this team may connect to this database (PUBLIC can, by default).
REVOKE ALL ON DATABASE :"db" FROM PUBLIC;
GRANT CONNECT, TEMPORARY ON DATABASE :"db" TO :"role";
ALTER DATABASE :"db" CONNECTION LIMIT :conn_limit;

-- Inside the database: the team may create and use objects in the public schema.
\connect :"db"
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE, CREATE ON SCHEMA public TO :"role";
