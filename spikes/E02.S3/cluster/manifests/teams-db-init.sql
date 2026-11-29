-- Once per teams server: nobody but the admin may connect to the maintenance databases,
-- so a team role can only ever open its own database. (On DigitalOcean also "defaultdb".)
\set ON_ERROR_STOP on
REVOKE CONNECT ON DATABASE postgres FROM PUBLIC;
REVOKE CONNECT ON DATABASE template1 FROM PUBLIC;
