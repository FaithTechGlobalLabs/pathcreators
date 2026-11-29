"""privacy: pseudonymise a deleted account in the audit log (E14.S5, NFR-11)

The audit log stays append-only (``14fda444b7f8``): the app role has no UPDATE or DELETE on
``audit_events`` and can't switch its triggers off. Deleting an account must still cut the link
between the person and their history without deleting the history (who approved which team,
who removed whom stays accountable). This migration adds the one narrow way to do that.

**Proof that this transaction deletes this account.** ``privacy_begin_erasure(subject)``
(``SECURITY DEFINER``) refuses an account that doesn't exist, holds a granted role, or whose
audit history shows a role granted and never revoked; otherwise it writes a row to
``privacy_erasure_marks`` with the current transaction id. The app role has no rights on that
table, so only the function can write it, and a deferred constraint trigger refuses to commit a
transaction that leaves a mark behind (so a mark never stores a deleted person's id).

**The rewrite.** ``privacy_pseudonymise_audit(subject, pseudonym)`` (``SECURITY DEFINER``)
refuses unless: this transaction holds the subject's mark; the subject's ``users`` row is gone;
this transaction wrote an ``account.deleted`` entry targeting the subject after the mark; the
pseudonym is a "Deleted account" placeholder with no identity and no role; and the pseudonym is
new to the log. It then rewrites, in entries about the subject only:

* ``actor_user_id`` where the actor is that user;
* ``target_id`` only where ``target_type = 'user'`` and it is that user;
* in ``details``, values equal to the subject under person keys (``user_id``, ``*_user_id``,
  ``*_user_ids``; never ``github_*``), at any depth; and GitHub ids and logins become
  ``[removed]``. No other key and no other target type is touched.

It consumes the mark and appends ``audit.pseudonymised`` (pseudonym and count).
``privacy_scrub_erased_audit()`` only replaces GitHub ids and logins in entries whose user actor
or user target is a placeholder (written by background work after the deletion).

**The trigger enforces the same rule.** An UPDATE passes only while one of those functions has
set the transaction-local ``pathcreators.audit_pseudonymising`` (to ``rewrite:<subject>:
<pseudonym>`` or ``scrub``), the entry's identity, time, action, actor type and name, target
type, event and team are unchanged, and the new actor, target and details are exactly what the
rule above computes from the old ones. DELETE and TRUNCATE are refused as before.

Every function pins ``search_path = pg_catalog, pg_temp`` and names objects with their schema.
If the app role is configured but missing, the migration fails instead of skipping the grants.

Also: indexes on ``audit_events (actor_user_id)`` and a GIN index over ``details``
(``jsonb_path_ops``) for the member's export.

Downgrading drops all of it and restores the original trigger function.

Revision ID: 0141565d72c4
Revises: b3d1f0a7c2e4
Create Date: 2026-11-29 12:00:00.000000+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op

revision: str = "0141565d72c4"
down_revision: str | Sequence[str] | None = "b3d1f0a7c2e4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DELETED_EMAIL = "deleted-account@pathcreators.invalid"
DELETED_NAME = "Deleted account"
FLAG = "pathcreators.audit_pseudonymising"
SAFE = "SET search_path = pg_catalog, pg_temp"
IDENTIFYING = (
    "ARRAY['github_user_id', 'github_login', 'github_username', 'accepted_login', 'login']"
)

ORIGINAL_APPEND_ONLY = """
CREATE OR REPLACE FUNCTION audit_events_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'audit_events is append-only: % is not allowed', TG_OP
        USING ERRCODE = 'insufficient_privilege';
END
$$
"""

IS_PERSON_KEY = f"""
CREATE FUNCTION public.privacy_is_person_key(k text) RETURNS boolean
LANGUAGE sql IMMUTABLE {SAFE} AS $$
    SELECT k ~ '(^|_)user_ids?$' AND k !~ '^github'
$$
"""

MENTIONS = f"""
CREATE FUNCTION public.privacy_details_mention(d jsonb, subject_id text) RETURNS boolean
LANGUAGE plpgsql IMMUTABLE {SAFE} AS $$
DECLARE k text; v jsonb;
BEGIN
    IF jsonb_typeof(d) = 'object' THEN
        FOR k, v IN SELECT * FROM jsonb_each(d) LOOP
            IF public.privacy_is_person_key(k) THEN
                IF v = to_jsonb(subject_id) THEN RETURN true; END IF;
                IF jsonb_typeof(v) = 'array' AND v @> jsonb_build_array(subject_id) THEN
                    RETURN true;
                END IF;
            ELSIF jsonb_typeof(v) IN ('object', 'array')
                  AND public.privacy_details_mention(v, subject_id) THEN
                RETURN true;
            END IF;
        END LOOP;
    ELSIF jsonb_typeof(d) = 'array' THEN
        FOR v IN SELECT * FROM jsonb_array_elements(d) LOOP
            IF jsonb_typeof(v) IN ('object', 'array')
               AND public.privacy_details_mention(v, subject_id) THEN
                RETURN true;
            END IF;
        END LOOP;
    END IF;
    RETURN false;
END
$$
"""  # noqa: S608 - constants only, no input

REWRITE = f"""
CREATE FUNCTION public.privacy_rewrite_details(
    d jsonb, subject_id text, pseudonym_id text, scrub boolean
) RETURNS jsonb
LANGUAGE plpgsql IMMUTABLE {SAFE} AS $$
DECLARE k text; v jsonb; result jsonb;
BEGIN
    IF jsonb_typeof(d) = 'object' THEN
        result := '{{}}'::jsonb;
        FOR k, v IN SELECT * FROM jsonb_each(d) LOOP
            IF scrub AND k = ANY ({IDENTIFYING}) AND v <> 'null'::jsonb THEN
                v := '"[removed]"'::jsonb;
            ELSIF public.privacy_is_person_key(k) AND subject_id <> ''
                  AND v = to_jsonb(subject_id) THEN
                v := to_jsonb(pseudonym_id);
            ELSIF public.privacy_is_person_key(k) AND subject_id <> ''
                  AND jsonb_typeof(v) = 'array' THEN
                SELECT coalesce(jsonb_agg(
                           CASE WHEN x = to_jsonb(subject_id) THEN to_jsonb(pseudonym_id)
                                ELSE x END ORDER BY n), '[]'::jsonb)
                INTO v FROM jsonb_array_elements(v) WITH ORDINALITY AS t(x, n);
            ELSIF jsonb_typeof(v) IN ('object', 'array') THEN
                v := public.privacy_rewrite_details(v, subject_id, pseudonym_id, scrub);
            END IF;
            result := result || jsonb_build_object(k, v);
        END LOOP;
        RETURN result;
    ELSIF jsonb_typeof(d) = 'array' THEN
        SELECT coalesce(jsonb_agg(
                   CASE WHEN jsonb_typeof(x) IN ('object', 'array')
                        THEN public.privacy_rewrite_details(x, subject_id, pseudonym_id, scrub)
                        ELSE x END ORDER BY n), '[]'::jsonb)
        INTO result FROM jsonb_array_elements(d) WITH ORDINALITY AS t(x, n);
        RETURN result;
    END IF;
    RETURN d;
END
$$
"""  # noqa: S608 - constants only, no input

ABOUT = f"""
CREATE FUNCTION public.privacy_entry_about(
    actor_type text, actor_user_id uuid, target_type text, target_id text, details jsonb,
    subject_id uuid
) RETURNS boolean
LANGUAGE sql IMMUTABLE {SAFE} AS $$
    SELECT (actor_type = 'user' AND actor_user_id = subject_id)
        OR (target_type = 'user' AND target_id = subject_id::text)
        OR public.privacy_details_mention(details, subject_id::text)
$$
"""

APPEND_ONLY = f"""
CREATE OR REPLACE FUNCTION public.audit_events_append_only() RETURNS trigger
LANGUAGE plpgsql {SAFE} AS $$
DECLARE mode text; subject_id uuid; pseudonym_id uuid;
BEGIN
    IF TG_OP = 'UPDATE' THEN
        mode := coalesce(current_setting('{FLAG}', true), '');
        IF mode <> ''
           AND NEW.id = OLD.id AND NEW.seq = OLD.seq AND NEW.at = OLD.at
           AND NEW.actor_type = OLD.actor_type
           AND NEW.actor_name IS NOT DISTINCT FROM OLD.actor_name
           AND NEW.action = OLD.action
           AND NEW.target_type = OLD.target_type
           AND NEW.event_id IS NOT DISTINCT FROM OLD.event_id
           AND NEW.team_id IS NOT DISTINCT FROM OLD.team_id THEN
            IF mode = 'scrub' THEN
                IF NEW.actor_user_id IS NOT DISTINCT FROM OLD.actor_user_id
                   AND NEW.target_id IS NOT DISTINCT FROM OLD.target_id
                   AND NEW.details = public.privacy_rewrite_details(OLD.details, '', '', true)
                THEN
                    RETURN NEW;
                END IF;
            ELSIF mode LIKE 'rewrite:%' THEN
                subject_id := split_part(mode, ':', 2)::uuid;
                pseudonym_id := split_part(mode, ':', 3)::uuid;
                IF public.privacy_entry_about(OLD.actor_type, OLD.actor_user_id,
                                              OLD.target_type, OLD.target_id, OLD.details,
                                              subject_id)
                   AND NEW.actor_user_id IS NOT DISTINCT FROM (
                       CASE WHEN OLD.actor_type = 'user' AND OLD.actor_user_id = subject_id
                            THEN pseudonym_id ELSE OLD.actor_user_id END)
                   AND NEW.target_id IS NOT DISTINCT FROM (
                       CASE WHEN OLD.target_type = 'user' AND OLD.target_id = subject_id::text
                            THEN pseudonym_id::text ELSE OLD.target_id END)
                   AND NEW.details = public.privacy_rewrite_details(
                       OLD.details, subject_id::text, pseudonym_id::text, true)
                THEN
                    RETURN NEW;
                END IF;
            END IF;
        END IF;
    END IF;
    RAISE EXCEPTION 'audit_events is append-only: % is not allowed', TG_OP
        USING ERRCODE = 'insufficient_privilege';
END
$$
"""

MARKS_TABLE = """
CREATE TABLE public.privacy_erasure_marks (
    subject uuid NOT NULL,
    txid bigint NOT NULL,
    audit_seq bigint NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    id uuid NOT NULL DEFAULT gen_random_uuid(),
    CONSTRAINT pk_privacy_erasure_marks PRIMARY KEY (id),
    CONSTRAINT uq_privacy_erasure_marks_subject UNIQUE (subject)
)
"""

MARKS_CONSUMED = f"""
CREATE FUNCTION public.privacy_erasure_marks_consumed() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER {SAFE} AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM public.privacy_erasure_marks WHERE id = NEW.id) THEN
        RAISE EXCEPTION 'an account deletion began but its audit log was not pseudonymised'
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    RETURN NULL;
END
$$
"""  # noqa: S608 - constants only, no input

BEGIN_ERASURE = f"""
CREATE FUNCTION public.privacy_begin_erasure(subject_id uuid) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER {SAFE} AS $$
DECLARE granted bigint; revoked bigint;
BEGIN
    IF subject_id IS NULL OR NOT EXISTS (SELECT 1 FROM public.users WHERE id = subject_id) THEN
        RAISE EXCEPTION 'privacy_begin_erasure: no such account'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    IF EXISTS (SELECT 1 FROM public.role_grants WHERE user_id = subject_id) THEN
        RAISE EXCEPTION 'an account with a granted role can''t be erased'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    SELECT count(*) FILTER (WHERE action = 'role.granted'),
           count(*) FILTER (WHERE action = 'role.revoked')
    INTO granted, revoked
    FROM public.audit_events
    WHERE target_type = 'user' AND target_id = subject_id::text
      AND action IN ('role.granted', 'role.revoked');
    IF granted > revoked THEN
        RAISE EXCEPTION 'the audit log shows a role this account was granted and never lost'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    INSERT INTO public.privacy_erasure_marks (subject, txid, audit_seq)
    VALUES (subject_id, pg_current_xact_id()::text::bigint,
            coalesce((SELECT max(seq) FROM public.audit_events), 0));
END
$$
"""  # noqa: S608 - constants only, no input

PSEUDONYMISE = f"""
CREATE FUNCTION public.privacy_pseudonymise_audit(subject_id uuid, pseudonym_id uuid)
RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER {SAFE} AS $$
DECLARE
    mark_id uuid;
    mark_seq bigint;
    rewritten bigint;
BEGIN
    IF subject_id IS NULL OR pseudonym_id IS NULL OR subject_id = pseudonym_id THEN
        RAISE EXCEPTION 'privacy_pseudonymise_audit needs two different ids'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    SELECT m.id, m.audit_seq INTO mark_id, mark_seq
    FROM public.privacy_erasure_marks m
    WHERE m.subject = subject_id AND m.txid = pg_current_xact_id()::text::bigint;
    IF mark_id IS NULL THEN
        RAISE EXCEPTION 'only an account this transaction is deleting can be pseudonymised'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF EXISTS (SELECT 1 FROM public.users WHERE id = subject_id) THEN
        RAISE EXCEPTION 'only a deleted account can be pseudonymised'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM public.audit_events a
        WHERE a.action = 'account.deleted' AND a.target_type = 'user'
          AND a.target_id = subject_id::text AND a.seq > mark_seq
          AND a.xmin = pg_current_xact_id()::xid
    ) THEN
        RAISE EXCEPTION 'the deletion must be audited (account.deleted) in this transaction'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM public.users u
        WHERE u.id = pseudonym_id AND u.email = '{DELETED_EMAIL}'
          AND u.display_name = '{DELETED_NAME}' AND u.disabled_at IS NOT NULL
    ) OR EXISTS (SELECT 1 FROM public.user_identities WHERE user_id = pseudonym_id)
      OR EXISTS (SELECT 1 FROM public.role_grants WHERE user_id = pseudonym_id) THEN
        RAISE EXCEPTION 'the pseudonym must be a deleted-account placeholder'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF EXISTS (
        SELECT 1 FROM public.audit_events a
        WHERE a.actor_user_id = pseudonym_id
           OR (a.target_type = 'user' AND a.target_id = pseudonym_id::text)
    ) THEN
        RAISE EXCEPTION 'the pseudonym is already in the audit log'
            USING ERRCODE = 'insufficient_privilege';
    END IF;

    PERFORM set_config('{FLAG}', 'rewrite:' || subject_id || ':' || pseudonym_id, true);
    UPDATE public.audit_events a SET
        actor_user_id = CASE WHEN a.actor_type = 'user' AND a.actor_user_id = subject_id
                             THEN pseudonym_id ELSE a.actor_user_id END,
        target_id = CASE WHEN a.target_type = 'user' AND a.target_id = subject_id::text
                         THEN pseudonym_id::text ELSE a.target_id END,
        details = public.privacy_rewrite_details(
            a.details, subject_id::text, pseudonym_id::text, true)
    WHERE (a.actor_type = 'user' AND a.actor_user_id = subject_id)
       OR (a.target_type = 'user' AND a.target_id = subject_id::text)
       OR (strpos(a.details::text, subject_id::text) > 0
           AND public.privacy_details_mention(a.details, subject_id::text));
    GET DIAGNOSTICS rewritten = ROW_COUNT;
    PERFORM set_config('{FLAG}', '', true);

    DELETE FROM public.privacy_erasure_marks WHERE id = mark_id;
    INSERT INTO public.audit_events
        (actor_type, actor_name, action, target_type, target_id, details)
    VALUES ('system', 'privacy', 'audit.pseudonymised', 'user', pseudonym_id::text,
            jsonb_build_object('entries', rewritten));
    RETURN rewritten;
END
$$
"""  # noqa: S608 - constants only, no input

SCRUB_ERASED = f"""
CREATE FUNCTION public.privacy_scrub_erased_audit() RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER {SAFE} AS $$
DECLARE scrubbed bigint;
BEGIN
    PERFORM set_config('{FLAG}', 'scrub', true);
    WITH placeholders AS (
        SELECT u.id FROM public.users u
        WHERE u.email = '{DELETED_EMAIL}' AND u.display_name = '{DELETED_NAME}'
          AND u.disabled_at IS NOT NULL
          AND NOT EXISTS (SELECT 1 FROM public.user_identities i WHERE i.user_id = u.id)
    )
    UPDATE public.audit_events a
    SET details = public.privacy_rewrite_details(a.details, '', '', true)
    WHERE ((a.actor_type = 'user' AND a.actor_user_id IN (SELECT id FROM placeholders))
           OR (a.target_type = 'user'
               AND a.target_id IN (SELECT id::text FROM placeholders)))
      AND a.details <> public.privacy_rewrite_details(a.details, '', '', true);
    GET DIAGNOSTICS scrubbed = ROW_COUNT;
    PERFORM set_config('{FLAG}', '', true);
    RETURN scrubbed;
END
$$
"""  # noqa: S608 - constants only, no input

APP_FUNCTIONS = (
    "public.privacy_begin_erasure(uuid)",
    "public.privacy_pseudonymise_audit(uuid, uuid)",
    "public.privacy_scrub_erased_audit()",
)
HELPERS = (
    "public.privacy_entry_about(text, uuid, text, text, jsonb, uuid)",
    "public.privacy_rewrite_details(jsonb, text, text, boolean)",
    "public.privacy_details_mention(jsonb, text)",
    "public.privacy_is_person_key(text)",
)


def _app_role() -> str | None:
    """The quoted app role, or None when the app and migrations share one user. A configured
    role that doesn't exist is an error: the grants below must not be skipped silently."""
    role, _password = context.config.attributes.get("app_role_credentials") or (None, None)
    conn = op.get_bind()
    owner = conn.execute(sa.text("SELECT current_user")).scalar()
    if not role or role == owner:
        return None
    exists = conn.execute(sa.text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": role}).first()
    if exists is None:
        raise RuntimeError(
            f"The app's database role {role!r} doesn't exist, so the privacy functions can't be "
            "granted to it. Run the migrations from the start (the events migration creates "
            "it), or create the role, then run this migration again."
        )
    quoted = conn.execute(sa.text("SELECT quote_ident(CAST(:r AS text))"), {"r": role}).scalar()
    return str(quoted)


def upgrade() -> None:
    conn = op.get_bind()
    q = _app_role()
    for statement in (IS_PERSON_KEY, MENTIONS, REWRITE, ABOUT, APPEND_ONLY):
        conn.exec_driver_sql(statement)
    conn.exec_driver_sql(MARKS_TABLE)
    conn.exec_driver_sql(MARKS_CONSUMED)
    conn.exec_driver_sql(
        "CREATE CONSTRAINT TRIGGER privacy_erasure_marks_consumed"
        " AFTER INSERT ON public.privacy_erasure_marks DEFERRABLE INITIALLY DEFERRED"
        " FOR EACH ROW EXECUTE FUNCTION public.privacy_erasure_marks_consumed()"
    )
    for statement in (BEGIN_ERASURE, PSEUDONYMISE, SCRUB_ERASED):
        conn.exec_driver_sql(statement)
    conn.exec_driver_sql(
        "CREATE INDEX ix_audit_events_actor_user_id ON public.audit_events (actor_user_id)"
    )
    conn.exec_driver_sql(
        "CREATE INDEX ix_audit_events_details_path ON public.audit_events"
        " USING gin (details jsonb_path_ops)"
    )
    conn.exec_driver_sql("REVOKE ALL ON public.privacy_erasure_marks FROM PUBLIC")
    for function in (*APP_FUNCTIONS, "public.privacy_erasure_marks_consumed()"):
        conn.exec_driver_sql(f"REVOKE ALL ON FUNCTION {function} FROM PUBLIC")
    if q is not None:
        # The default privileges from 14fda444b7f8 granted the app role this new table.
        conn.exec_driver_sql(f"REVOKE ALL ON public.privacy_erasure_marks FROM {q}")
        for function in APP_FUNCTIONS:
            conn.exec_driver_sql(f"GRANT EXECUTE ON FUNCTION {function} TO {q}")


def downgrade() -> None:
    conn = op.get_bind()
    conn.exec_driver_sql("DROP INDEX public.ix_audit_events_details_path")
    conn.exec_driver_sql("DROP INDEX public.ix_audit_events_actor_user_id")
    for function in APP_FUNCTIONS:
        conn.exec_driver_sql(f"DROP FUNCTION {function}")
    conn.exec_driver_sql("DROP TABLE public.privacy_erasure_marks")  # its trigger goes too
    conn.exec_driver_sql("DROP FUNCTION public.privacy_erasure_marks_consumed()")
    conn.exec_driver_sql(ORIGINAL_APPEND_ONLY)
    for function in HELPERS:
        conn.exec_driver_sql(f"DROP FUNCTION {function}")
