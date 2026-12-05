"""Restoring a dump into a database that has newer tables than the dump (psql mocked)."""

import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    from api import backup as backup_api
    from services import restore_schema

    DEPS_AVAILABLE = True
except ModuleNotFoundError:
    DEPS_AVAILABLE = False


DUMP = "SET statement_timeout = 0;\n"
DUMP_TABLES = {"users", "collection", "cards"}

# The owner's case: the newer server has tables the old production dump does not.
NEWER_SCHEMA_EDGES = [
    ("progress_state", "users"),
    ("user_events", "users"),
    ("user_daily_activity", "users"),
    ("user_achievements", "users"),
    ("notification_queue", "users"),
    ("binder_slots", "binders"),  # binders is not in the dump: untouched chain
    ("collection", "users"),  # in the dump itself
    ("collection", "cards"),
    ("unrelated_child", "unrelated_parent"),
    ("achievement_rewards", "user_achievements"),  # transitive
]


class PlanTests(unittest.TestCase):
    def setUp(self):
        if not DEPS_AVAILABLE:
            self.skipTest("backend dependencies are not installed")

    def test_closure_is_transitive_and_excludes_the_dump_and_unrelated_tables(self):
        dropped = restore_schema.compute_dependent_tables(
            {"users", "cards", "collection"}, NEWER_SCHEMA_EDGES
        )
        self.assertEqual(
            dropped,
            [
                "achievement_rewards",
                "notification_queue",
                "progress_state",
                "user_achievements",
                "user_daily_activity",
                "user_events",
            ],
        )

    def test_closure_is_empty_when_nothing_depends_on_the_dump(self):
        self.assertEqual(
            restore_schema.compute_dependent_tables(
                {"users"}, [("unrelated_child", "unrelated_parent"), ("users", "users")]
            ),
            [],
        )

    def test_closure_survives_cycles(self):
        self.assertEqual(
            restore_schema.compute_dependent_tables({"a"}, [("b", "a"), ("c", "b"), ("b", "c")]),
            ["b", "c"],
        )

    def test_drop_sql_quotes_catalog_names(self):
        sql = restore_schema.build_drop_sql(['we"ird', "progress_state"])
        self.assertEqual(
            sql,
            'DROP TABLE IF EXISTS "public"."progress_state", "public"."we""ird" CASCADE;',
        )
        self.assertIsNone(restore_schema.build_drop_sql([]))

    def _plan(self, created, dropped, tables, edges=NEWER_SCHEMA_EDGES):
        return restore_schema.plan_restore(created, dropped, {"host": "x"}, fetch=lambda _params: (tables, edges))

    def test_a_partial_dump_reports_every_table_it_would_empty(self):
        plan = self._plan(DUMP_TABLES, DUMP_TABLES, sorted(DUMP_TABLES))
        self.assertEqual(plan.drop_first, plan.emptied)
        self.assertIn("progress_state", plan.emptied)
        self.assertNotIn("users", plan.emptied)
        self.assertNotIn("unrelated_child", plan.emptied)

    def test_tables_every_restore_clears_need_no_confirmation(self):
        edges = [("user_sessions", "users"), ("idempotency_keys", "users")]
        plan = self._plan({"users"}, {"users"}, ["users"], edges)
        self.assertEqual(plan.drop_first, ["idempotency_keys", "user_sessions"])
        self.assertEqual(plan.emptied, [])

    def test_a_table_dropped_but_not_created_again_counts_as_emptied(self):
        plan = self._plan({"cards"}, {"cards", "collection", "gone_already"}, ["cards", "collection"], [])
        self.assertEqual(plan.emptied, ["collection"])
        self.assertEqual(plan.drop_first, [])

    def test_a_full_dump_loses_nothing(self):
        everything = ["users", "collection", "cards"]
        plan = self._plan(everything, everything, everything, [("collection", "users")])
        self.assertEqual((plan.drop_first, plan.emptied), ([], []))

    def test_an_unreadable_catalog_is_an_error_not_an_empty_plan(self):
        def broken(_params):
            raise OSError("no database")

        with self.assertRaises(OSError):
            restore_schema.plan_restore(DUMP_TABLES, set(), {}, fetch=broken)

    def test_drops_come_before_the_dump_and_the_session_purge_after_it(self):
        command = ["psql", "--single-transaction", "-v", "ON_ERROR_STOP=1", "-f", "/app/backups/r.sql"]
        wrapped = restore_schema.restore_command(command, ["progress_state"])
        self.assertEqual(wrapped.count("--single-transaction"), 1)
        self.assertEqual(wrapped[-6], "-c")
        self.assertTrue(wrapped[-5].startswith("DROP TABLE IF EXISTS"))
        self.assertEqual(wrapped[-4:], ["-f", "/app/backups/r.sql", "-c", restore_schema.CLEAR_SESSIONS_SQL])
        self.assertIn("DELETE FROM public.user_sessions", wrapped[-1])

    def test_without_drops_only_the_session_purge_is_added(self):
        command = ["psql", "--single-transaction", "-f", "/app/backups/r.sql"]
        self.assertEqual(
            restore_schema.restore_command(command, []), [*command, "-c", restore_schema.CLEAR_SESSIONS_SQL]
        )


class RestoreJobTests(unittest.TestCase):
    def setUp(self):
        if not DEPS_AVAILABLE:
            self.skipTest("backend dependencies are not installed")
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.params = {
            "user": "u", "password": "p", "host": "postgres", "port": "5432", "dbname": "d",
        }
        self.dump = Path(self.temp_dir.name) / "restore_x.sql"
        self.dump.write_text(DUMP, encoding="utf-8")
        self.command = ["psql", "--single-transaction", "-v", "ON_ERROR_STOP=1", "-f", str(self.dump)]
        patcher = patch.object(backup_api, "BACKUP_DIR", self.temp_dir.name)
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = patch.object(
            backup_api, "create_pre_restore_backup", return_value=Path("pre-restore-20260101T000000Z.sql")
        )
        self.safety_backup = patcher.start()
        self.addCleanup(patcher.stop)
        for name in ("_recreate_schema", "_mark_all_users_dirty", "_clear_idempotency_keys"):
            patcher = patch.object(backup_api, name)
            setattr(self, name.strip("_"), patcher.start())
            self.addCleanup(patcher.stop)
        self.addCleanup(self._reset_state)
        self._reset_state()

    @staticmethod
    def _reset_state():
        with backup_api._restore_lock:
            backup_api._restore_state.clear()
            backup_api._restore_state.update(backup_api._IDLE_RESTORE_STATE)

    def _job(self, drop_first=(), owner_lines=(), timeout=60):
        backup_api._run_restore_job(
            self.dump, self.command, {}, timeout, self.params, list(drop_first), set(owner_lines)
        )

    def _run(self, returncode=0, stderr="", drop_first=("progress_state", "user_events")):
        captured = {}

        def fake_run(command, **_kwargs):
            captured["command"] = command
            captured["dump"] = self.dump.read_bytes()
            return subprocess.CompletedProcess(command, returncode, "", stderr)

        with patch.object(backup_api.subprocess, "run", side_effect=fake_run):
            self._job(drop_first)
        self.captured = captured
        return captured["command"], backup_api._load_restore_state()

    def test_newer_schema_drops_dependents_in_the_dump_transaction_then_recreates(self):
        command, status = self._run()
        self.assertEqual(status["state"], "done", status)
        self.assertEqual(status["safety_backup"], "pre-restore-20260101T000000Z.sql")
        self.assertEqual(command.count("--single-transaction"), 1)
        drop_sql = command[command.index("-c") + 1]
        self.assertLess(command.index("-c"), command.index("-f"))
        self.assertIn('"public"."progress_state"', drop_sql)
        self.assertTrue(drop_sql.endswith("CASCADE;"))
        self.assertEqual(command[-1], restore_schema.CLEAR_SESSIONS_SQL)
        self.recreate_schema.assert_called_once_with()
        self.mark_all_users_dirty.assert_called_once_with()
        self.clear_idempotency_keys.assert_called_once_with()
        self.assertFalse(self.dump.exists())

    def test_nothing_is_restored_when_the_safety_backup_fails(self):
        self.safety_backup.side_effect = backup_api.PreRestoreBackupFailed("no safety copy")
        with patch.object(backup_api.subprocess, "run") as run:
            self._job()
        run.assert_not_called()
        status = backup_api._load_restore_state()
        self.assertEqual((status["state"], status["error"]), ("failed", "no safety copy"))
        self.recreate_schema.assert_not_called()
        self.assertFalse(self.dump.exists())

    def test_the_safety_backup_is_taken_before_psql_runs(self):
        order = []
        self.safety_backup.side_effect = lambda *_args: order.append("backup") or Path("pre-restore-x.sql")

        def fake_run(command, **_kwargs):
            order.append("psql")
            return subprocess.CompletedProcess(command, 0, "", "")

        with patch.object(backup_api.subprocess, "run", side_effect=fake_run):
            self._job()
        self.assertEqual(order, ["backup", "psql"])

    def test_owner_statements_are_blanked_before_psql_reads_the_file(self):
        self.dump.write_bytes(b"SET statement_timeout = 0;\nALTER TABLE public.t OWNER TO pokemon;\n")

        def fake_run(command, **_kwargs):
            self.assertEqual(self.dump.read_bytes(), b"SET statement_timeout = 0;\n\n")
            return subprocess.CompletedProcess(command, 0, "", "")

        with patch.object(backup_api.subprocess, "run", side_effect=fake_run):
            self._job(owner_lines={2})
        self.assertEqual(backup_api._load_restore_state()["state"], "done")
        self.assertEqual([path.name for path in Path(self.temp_dir.name).glob("restore_x*")], [])

    def test_a_failed_restore_recreates_and_marks_nothing(self):
        command, status = self._run(returncode=3, stderr="ERROR: boom\n")
        self.assertIn("-c", command)  # the drops were in the transaction psql rolled back
        self.assertEqual(status["state"], "failed")
        self.assertIn("boom", status["error"])
        self.recreate_schema.assert_not_called()
        self.mark_all_users_dirty.assert_not_called()
        self.clear_idempotency_keys.assert_not_called()

    def test_a_timeout_recreates_and_marks_nothing(self):
        with patch.object(
            backup_api.subprocess, "run", side_effect=subprocess.TimeoutExpired("psql", 1)
        ):
            self._job(timeout=1)
        self.assertEqual(backup_api._load_restore_state()["state"], "failed")
        self.recreate_schema.assert_not_called()
        self.mark_all_users_dirty.assert_not_called()

    def test_schema_update_failure_is_reported_but_the_restore_still_finishes_its_steps(self):
        self.recreate_schema.side_effect = RuntimeError("migration broke")
        _command, status = self._run()
        self.assertEqual(status["state"], "failed")
        self.assertIn("Restart the server", status["error"])
        self.mark_all_users_dirty.assert_called_once_with()
        self.clear_idempotency_keys.assert_called_once_with()

    def test_order_is_psql_then_recreate_then_mark_dirty_then_clear_keys(self):
        order = []
        self.recreate_schema.side_effect = lambda: order.append("recreate")
        self.mark_all_users_dirty.side_effect = lambda: order.append("dirty")
        self.clear_idempotency_keys.side_effect = lambda: order.append("clear")
        self._run()
        self.assertEqual(order, ["recreate", "dirty", "clear"])


if __name__ == "__main__":
    unittest.main()
