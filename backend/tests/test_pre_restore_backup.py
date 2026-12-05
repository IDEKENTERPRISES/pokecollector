"""The safety dump taken before every restore (pg_dump mocked)."""

import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from services import pre_restore_backup
from services.restore_sql_guard import check_restore_sql

PARAMS = {"user": "pokemon", "password": "secret", "host": "postgres", "port": "5432", "dbname": "pokemon_tcg"}


class PreRestoreBackupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.command = None

    def _dump(self, returncode=0, content=b"SET statement_timeout = 0;\n"):
        def fake_pg_dump(command, **kwargs):
            self.command = command
            self.env = kwargs["env"]
            Path(command[command.index("-f") + 1]).write_bytes(content)
            return subprocess.CompletedProcess(command, returncode, "", "boom")

        with patch.object(pre_restore_backup.subprocess, "run", side_effect=fake_pg_dump):
            return pre_restore_backup.create_pre_restore_backup(PARAMS, self.folder, 60)

    def test_writes_a_named_dump_the_restore_accepts(self):
        path = self._dump()
        self.assertRegex(path.name, r"^pre-restore-\d{8}T\d{6}Z\.sql$")
        check_restore_sql(path)
        for flag in ("--clean", "--if-exists", "--no-owner", "--no-privileges"):
            self.assertIn(flag, self.command)
        self.assertEqual(self.env["PGPASSWORD"], "secret")
        self.assertEqual([item.name for item in self.folder.iterdir()], [path.name])

    def test_a_second_dump_in_the_same_second_does_not_overwrite_the_first(self):
        first, second = self._dump(), self._dump()
        self.assertNotEqual(first, second)
        self.assertTrue(first.exists() and second.exists())

    def test_failure_leaves_no_file_and_raises(self):
        for kwargs in ({"returncode": 1}, {"content": b""}):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(pre_restore_backup.PreRestoreBackupFailed):
                    self._dump(**kwargs)
                self.assertEqual(list(self.folder.iterdir()), [])
        with patch.object(pre_restore_backup.subprocess, "run", side_effect=FileNotFoundError()):
            with self.assertRaises(pre_restore_backup.PreRestoreBackupFailed):
                pre_restore_backup.create_pre_restore_backup(PARAMS, self.folder, 60)

    def test_only_the_newest_few_are_kept_and_other_backups_are_left_alone(self):
        for index in range(6):
            old = self.folder / f"pre-restore-2025010{index + 1}T000000Z.sql"
            old.write_bytes(b"x")
            stamp = time.time() - 1000 + index
            os.utime(old, (stamp, stamp))
        other = self.folder / "pre-wipe-20250101T000000Z.sql"
        other.write_bytes(b"x")
        with patch.dict(os.environ, {"PRE_RESTORE_BACKUP_KEEP": "3"}):
            newest = self._dump()
        self.assertEqual(
            sorted(item.name for item in self.folder.iterdir()),
            sorted([newest.name, "pre-restore-20250105T000000Z.sql", "pre-restore-20250106T000000Z.sql", other.name]),
        )


if __name__ == "__main__":
    unittest.main()
