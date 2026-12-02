"""The index update after a card sync: which indexes, in which order, a failing step, waiting for a manual job, the saved record and prod's default."""
import json
import os
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest.mock import patch

if os.name == "nt":  # api.recognize imports fcntl through the auth service; CI is Linux
    _fcntl = types.ModuleType("fcntl")
    _fcntl.LOCK_EX = _fcntl.LOCK_UN = 0
    _fcntl.flock = _fcntl.lockf = lambda *args, **kwargs: None
    sys.modules.setdefault("fcntl", _fcntl)

try:
    from services.card_match import jobs, variants, warmup

    DEPS_AVAILABLE = True
except ModuleNotFoundError:
    DEPS_AVAILABLE = False

skip = unittest.skipUnless(DEPS_AVAILABLE, "backend dependencies are not installed")

ROOT = Path(__file__).resolve().parents[2]
MODEL = "custom-f718bb84"
CUSTOM_OPTIONS = "names+number+art+custom+calibrated"
PLAIN_OPTIONS = "names+number+art"
DEFAULT_ORDER = ["dinov2-small", "dinov2-small-art"]


def register_model(data_dir: Path) -> None:
    folder = data_dir / "models"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "registry.json").write_text(json.dumps([{"id": MODEL, "name": "test", "uploaded_at": "2026-11-18T00:00:00+00:00"}]), encoding="utf-8")


class Builds:
    """A fake build: records the order, answers a count per index, fails the names in ``fail``."""

    def __init__(self, fail=()):
        self.calls = []
        self.fail = set(fail)

    def __call__(self, name):
        self.calls.append(name)
        if name in self.fail:
            raise RuntimeError("disk full")
        return {"embedded": 10}


@skip
class AfterSyncTests(unittest.TestCase):
    def setUp(self):
        jobs.jobs.wait()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        patcher = patch.object(warmup, "promote_picture_model")
        self.promote = patcher.start()
        self.addCleanup(patcher.stop)
        env = patch.dict(os.environ, {"CARD_MATCH_CUSTOM_MODEL": "", "CARD_MATCH_OPTIONS": CUSTOM_OPTIONS})
        env.start()
        self.addCleanup(env.stop)

    def run_update(self, builds, **kwargs):
        return jobs.update_after_sync(data_dir=self.dir, build=builds, **kwargs)

    def test_custom_in_use_updates_custom_whole_art_then_default_whole_art(self):
        register_model(self.dir)
        builds = Builds()
        record = self.run_update(builds)
        self.assertEqual(builds.calls, [MODEL, MODEL + "-art"] + DEFAULT_ORDER)
        self.assertEqual(record["added"], 40)
        self.assertIsNone(record["error"])
        self.promote.assert_called_once()

    def test_custom_not_in_the_options_updates_only_the_default(self):
        register_model(self.dir)
        builds = Builds()
        with patch.dict(os.environ, {"CARD_MATCH_OPTIONS": PLAIN_OPTIONS}):
            self.run_update(builds)
        self.assertEqual(builds.calls, DEFAULT_ORDER)
        self.promote.assert_not_called()

    def test_custom_selected_but_not_uploaded_updates_only_the_default_without_error(self):
        builds = Builds()
        record = self.run_update(builds)
        self.assertEqual(builds.calls, DEFAULT_ORDER)
        self.assertIsNone(record["error"])

    def test_pinned_model_that_is_not_uploaded_is_skipped_too(self):
        register_model(self.dir)
        builds = Builds()
        with patch.dict(os.environ, {"CARD_MATCH_CUSTOM_MODEL": "custom-00000000"}):
            record = self.run_update(builds)
        self.assertEqual(builds.calls, DEFAULT_ORDER)
        self.assertIsNone(record["error"])

    def test_a_failing_step_does_not_stop_the_next_and_is_recorded(self):
        register_model(self.dir)
        builds = Builds(fail={MODEL})
        record = self.run_update(builds)
        self.assertEqual(builds.calls, [MODEL, MODEL + "-art"] + DEFAULT_ORDER)
        self.assertIn("disk full", record["error"])
        self.assertEqual(record["steps"][0]["error"], "disk full")
        self.assertEqual(record["added"], 30)

    def test_the_record_is_saved_for_scanner_lab(self):
        self.assertIsNone(jobs.read_after_sync(self.dir))
        record = self.run_update(Builds())
        saved = jobs.read_after_sync(self.dir)
        self.assertEqual(saved, record)
        self.assertEqual([step["index"] for step in saved["steps"]], DEFAULT_ORDER)
        self.assertTrue(saved["at"])

    def test_a_manual_job_running_makes_it_wait_its_turn(self):
        release = threading.Event()
        order = []
        started, _ = jobs.jobs.start("index", lambda: (order.append("manual"), release.wait(5))[0] and None)
        self.assertTrue(started)
        builds = Builds()
        result = {}
        with patch.object(jobs, "AFTER_SYNC_POLL_SECONDS", 0.01):
            worker = threading.Thread(target=lambda: result.update(self.run_update(builds)))
            worker.start()
            time.sleep(0.2)
            self.assertEqual(builds.calls, [])  # still waiting
            release.set()
            worker.join(10)
        self.assertEqual(builds.calls, DEFAULT_ORDER)
        self.assertIsNone(result["error"])

    def test_gives_up_with_an_error_when_the_manual_job_never_ends(self):
        release = threading.Event()
        jobs.jobs.start("index", lambda: release.wait(5) and None)
        self.addCleanup(lambda: (release.set(), jobs.jobs.wait()))
        builds = Builds()
        with patch.object(jobs, "AFTER_SYNC_POLL_SECONDS", 0.01):
            record = self.run_update(builds, turn_seconds=0.05)
        self.assertEqual(builds.calls, [])
        self.assertIn("another job", record["error"])


@skip
class TriggerTests(unittest.TestCase):
    def test_env_off_does_nothing(self):
        warmer = types.SimpleNamespace(is_running=lambda: False)
        with patch.dict(os.environ, {"SCAN_MATCHER_INDEX_AFTER_SYNC": "0"}), patch.object(jobs, "update_after_sync") as update, \
                patch.object(jobs.threading, "Thread") as thread:
            jobs.index_after_warmup(warmer)
        update.assert_not_called()
        thread.assert_not_called()

    def test_env_on_updates_after_the_warmer_finishes(self):
        warmer = types.SimpleNamespace(is_running=lambda: False)
        done = threading.Event()
        with patch.dict(os.environ, {"SCAN_MATCHER_INDEX_AFTER_SYNC": "1"}), patch.object(jobs, "update_after_sync", side_effect=done.set) as update:
            jobs.index_after_warmup(warmer)
            self.assertTrue(done.wait(5))
        update.assert_called_once()


class ComposeTests(unittest.TestCase):
    def text(self, name):
        path = ROOT / name
        if not path.exists():  # the backend image has no compose files (CI runs the tests inside it)
            self.skipTest(f"{name} is not in this checkout")
        return path.read_text(encoding="utf-8")

    def test_prod_updates_after_a_sync_by_default(self):
        self.assertIn("SCAN_MATCHER_INDEX_AFTER_SYNC: ${SCAN_MATCHER_INDEX_AFTER_SYNC:-1}", self.text("docker-compose.portainer.yml"))

    def test_nonprod_keeps_its_explicit_one(self):
        self.assertIn('SCAN_MATCHER_INDEX_AFTER_SYNC: "1"', self.text("docker-compose.nonprod.yml"))


if __name__ == "__main__":
    unittest.main()
