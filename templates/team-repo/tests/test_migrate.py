"""Checks for the migration files and the rules around them:  python -m unittest"""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.migrate import MIGRATIONS, MigrationError, explain, load, pending, transaction_control


def folder_with(files: dict[str, str]) -> Path:
    path = Path(tempfile.mkdtemp())
    for name, sql in files.items():
        (path / name).write_text(sql, encoding="utf-8")
    return path


class MigrationFilesTest(unittest.TestCase):
    def test_our_migrations_are_valid(self) -> None:
        names = [m.name for m in load(MIGRATIONS)]
        self.assertEqual(names[0], "001_create_visits.sql")

    def test_they_run_in_number_order(self) -> None:
        folder = folder_with({"010_c.sql": "", "002_b.sql": "", "001_a.sql": "", "README.md": ""})
        self.assertEqual([m.name for m in load(folder)], ["001_a.sql", "002_b.sql", "010_c.sql"])

    def test_a_name_without_a_number_is_refused(self) -> None:
        with self.assertRaisesRegex(MigrationError, "name it like"):
            load(folder_with({"add notes.sql": ""}))

    def test_two_files_with_the_same_number_are_refused(self) -> None:
        with self.assertRaisesRegex(MigrationError, "same number"):
            load(folder_with({"002_a.sql": "", "002_b.sql": ""}))

    def test_begin_and_commit_are_refused(self) -> None:
        with self.assertRaisesRegex(MigrationError, "leave out 'BEGIN'"):
            load(folder_with({"001_a.sql": "BEGIN;\nCREATE TABLE t (id int);\nCOMMIT;\n"}))

    def test_every_way_of_ending_a_transaction_is_caught(self) -> None:
        for sql in (
            "begin;",
            "BEGIN ISOLATION LEVEL SERIALIZABLE;",
            "BEGIN WORK;",
            "START TRANSACTION;",
            "CREATE TABLE t (id int); COMMIT;",
            "CREATE TABLE t (id int); commit work;",
            "COMMIT TRANSACTION",
            "CREATE TABLE t (id int);END;",
            "END TRANSACTION;",
            "ROLLBACK;",
            "SELECT 1; ABORT;",
        ):
            self.assertIsNotNone(transaction_control(sql), sql)

    def test_words_in_comments_strings_and_bodies_are_fine(self) -> None:
        for sql in (
            "-- BEGIN; COMMIT;\nCREATE TABLE t (id int);",
            "/* END; */ CREATE TABLE t (id int);",
            "INSERT INTO notes (body) VALUES ('Begin; then commit;');",
            "SAVEPOINT a; ROLLBACK TO a;",
            "CREATE FUNCTION f() RETURNS int LANGUAGE sql BEGIN ATOMIC SELECT 1; END;",
            "CREATE FUNCTION g() RETURNS int AS $body$ BEGIN RETURN 1; END; $body$ LANGUAGE plpgsql;",
        ):
            self.assertIsNone(transaction_control(sql), sql)

    def test_a_function_body_may_say_begin(self) -> None:
        body = (
            "CREATE FUNCTION f() RETURNS int AS $$\nBEGIN\n  RETURN 1;\nEND;\n$$ LANGUAGE plpgsql;"
        )
        self.assertEqual(len(load(folder_with({"001_f.sql": body}))), 1)


class PendingTest(unittest.TestCase):
    def setUp(self) -> None:
        self.migrations = load(folder_with({"001_a.sql": "SELECT 1;", "002_b.sql": "SELECT 2;"}))

    def test_only_new_files_are_pending(self) -> None:
        first = self.migrations[0]
        todo = pending(self.migrations, {first.name: first.checksum})
        self.assertEqual([m.name for m in todo], ["002_b.sql"])

    def test_a_changed_file_is_refused(self) -> None:
        with self.assertRaisesRegex(MigrationError, "changed after it ran"):
            pending(self.migrations, {"001_a.sql": "not the same"})

    def test_a_removed_file_is_refused(self) -> None:
        with self.assertRaisesRegex(MigrationError, "the file is gone"):
            pending(self.migrations, {"000_gone.sql": "x"})

    def ran(self, *names: str) -> dict[str, str]:
        known = {m.name: m.checksum for m in self.migrations}
        return {n: known.get(n, "from a newer version") for n in names}

    def test_files_from_a_newer_version_are_fine(self) -> None:
        # An older pod restarts after a newer version ran 003 and 004 (or 003 was reverted).
        applied = self.ran("001_a.sql", "002_b.sql", "003_c.sql", "004_d.sql")
        self.assertEqual(pending(self.migrations, applied), [])
        older = self.migrations[:1]
        self.assertEqual(pending(older, applied), [])

    def test_an_unknown_file_numbered_inside_this_version_is_refused(self) -> None:
        with self.assertRaisesRegex(MigrationError, "the file is gone"):
            pending(self.migrations, self.ran("001_a.sql", "002_other.sql"))

    def test_a_file_that_would_run_out_of_order_is_refused(self) -> None:
        migrations = load(folder_with({"001_a.sql": "", "002_b.sql": "", "003_c.sql": ""}))
        applied = {m.name: m.checksum for m in migrations if m.name != "002_b.sql"}
        with self.assertRaisesRegex(MigrationError, "Give it a number after 3"):
            pending(migrations, applied)


class ExplainTest(unittest.TestCase):
    def test_a_permission_error_says_what_is_allowed(self) -> None:
        error = Exception({"C": "42501", "M": "permission denied to create database"})
        text = explain(error)
        self.assertIn("permission denied to create database", text)
        self.assertIn("'public' schema", text)

    def test_a_full_database_says_what_to_do(self) -> None:
        error = Exception(
            {"C": "25006", "M": "cannot execute CREATE TABLE in a read-only transaction"}
        )
        self.assertIn("size limit", explain(error))

    def test_a_not_null_column_on_a_table_with_rows_says_what_to_do(self) -> None:
        error = Exception(
            {"C": "23502", "M": 'column "prayed" of relation "requests" contains null values'}
        )
        sql = "ALTER TABLE requests ADD COLUMN prayed boolean NOT NULL;"
        live_url = {"DATABASE_URL": "postgresql://h/db?sslmode=verify-full"}
        with mock.patch.dict(os.environ, live_url):
            live = explain(error, sql)
        self.assertIn("contains null values", live)
        self.assertIn("NOT NULL DEFAULT", live)
        self.assertIn("on your team's database", live)
        self.assertIn("fix it (don't add a new one)", live)
        with mock.patch.dict(os.environ, {"DATABASE_URL": "postgresql://h/db?sslmode=disable"}):
            self.assertIn("on your laptop's database", explain(error, sql))

    def test_set_not_null_on_empty_values_says_to_fill_them_first(self) -> None:
        error = Exception({"C": "23502", "M": 'column "name" of relation "r" contains null values'})
        text = explain(error, "ALTER TABLE r ALTER COLUMN name SET NOT NULL;")
        self.assertIn("Fill in the empty values first", text)
        self.assertNotIn("NOT NULL DEFAULT", text)

    def test_an_insert_without_a_value_says_to_give_one(self) -> None:
        message = 'null value in column "text" of relation "r" violates not-null constraint'
        error = Exception({"C": "23502", "M": message})
        text = explain(error, "INSERT INTO r (id) VALUES (1);")
        self.assertIn("value in the INSERT or UPDATE", text)

    def test_a_statement_that_runs_too_long_says_what_to_do(self) -> None:
        error = Exception({"C": "57014", "M": "canceling statement due to statement timeout"})
        self.assertIn("MIGRATE_STATEMENT_TIMEOUT", explain(error))


if __name__ == "__main__":
    unittest.main()
