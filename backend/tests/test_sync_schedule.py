import datetime
import os
import unittest
from unittest.mock import patch

try:
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    import main
    import services.scheduler as scheduler_module
    from database import Base, get_db
    from models import Card, Setting, SyncLog, User
    from services.auth import hash_password
    from services.login_throttle import login_throttle

    DEPS_AVAILABLE = True
except ModuleNotFoundError:
    DEPS_AVAILABLE = False

PASSWORD = "correct horse battery"
FULL = "full_sync_interval_days"
PRICE = "price_sync_interval_minutes"
ROUTES = (
    ("/api/sync/reschedule-full", "interval_days", FULL, 7),
    ("/api/sync/reschedule-prices", "interval_minutes", PRICE, 60),
)
OUT_OF_RANGE = {FULL: (0, -1, 31, "soon", None, 1.5), PRICE: (0, -30, 14, 1441, "soon", None)}


@unittest.skipUnless(DEPS_AVAILABLE, "FastAPI is not installed")
class SyncScheduleTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine)
        with self.Session() as db:
            db.add(User(username="admin", hashed_password=hash_password(PASSWORD), role="admin", is_active=True))
            db.add(User(username="misty", hashed_password=hash_password(PASSWORD), role="trainer", is_active=True))
            db.commit()

        def override_get_db():
            session = self.Session()
            try:
                yield session
            finally:
                session.close()

        main.app.dependency_overrides[get_db] = override_get_db
        self.env = patch.dict(os.environ, {"USER_MODE": "multi"})
        self.env.start()
        login_throttle.reset()
        self.client = TestClient(main.app)

    def tearDown(self):
        main.app.dependency_overrides.pop(get_db, None)
        self.env.stop()
        login_throttle.reset()

    def login(self, username):
        response = self.client.post("/api/auth/login", data={"username": username, "password": PASSWORD})
        self.assertEqual(response.status_code, 200, response.text)
        return {"Authorization": f"Bearer {response.json()['access_token']}"}

    def stored(self, key):
        with self.Session() as db:
            row = db.query(Setting).filter(Setting.key == key).first()
            return row.value if row else None

    def store(self, key, value):
        with self.Session() as db:
            db.add(Setting(key=key, value=value))
            db.commit()

    def test_trainer_is_refused_on_every_way_of_changing_the_schedule(self):
        headers = self.login("misty")
        with patch.object(scheduler_module, "reschedule_full_sync") as full, \
                patch.object(scheduler_module, "reschedule_price_sync") as price:
            for url, field, key, value in ROUTES:
                for body_value in (value, 0):
                    for response in (
                        self.client.post(url, json={field: body_value}, headers=headers),
                        self.client.post(f"/api/settings/{key}", json={"value": body_value}, headers=headers),
                        self.client.put("/api/settings/", json={key: body_value}, headers=headers),
                    ):
                        self.assertEqual(response.status_code, 403, response.text)
                self.assertIsNone(self.stored(key))
        full.assert_not_called()
        price.assert_not_called()

    def test_admin_can_change_the_schedule(self):
        headers = self.login("admin")
        with patch.object(scheduler_module, "reschedule_full_sync") as full, \
                patch.object(scheduler_module, "reschedule_price_sync") as price:
            for url, field, key, value in ROUTES:
                response = self.client.post(url, json={field: value}, headers=headers)
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(self.stored(key), str(value))
                response = self.client.post(f"/api/settings/{key}", json={"value": str(value)}, headers=headers)
                self.assertEqual(response.status_code, 200, response.text)
        full.assert_called_once_with(7)
        price.assert_called_once_with(60)

    def test_out_of_range_values_are_refused_and_not_stored(self):
        headers = self.login("admin")
        with patch.object(scheduler_module, "reschedule_full_sync") as full, \
                patch.object(scheduler_module, "reschedule_price_sync") as price:
            for url, field, key, _value in ROUTES:
                for bad in OUT_OF_RANGE[key]:
                    for response in (
                        self.client.post(url, json={field: bad}, headers=headers),
                        self.client.post(f"/api/settings/{key}", json={"value": bad}, headers=headers),
                        self.client.put("/api/settings/", json={key: bad}, headers=headers),
                    ):
                        self.assertEqual(response.status_code, 422, f"{url} {bad!r}: {response.text}")
                self.assertIsNone(self.stored(key))
        full.assert_not_called()
        price.assert_not_called()

    def test_stored_bad_values_are_clamped_when_read_at_startup(self):
        cases = (
            (scheduler_module._get_price_sync_interval_minutes, PRICE, "0", 15),
            (scheduler_module._get_price_sync_interval_minutes, PRICE, "-5", 15),
            (scheduler_module._get_price_sync_interval_minutes, PRICE, "999999", 1440),
            (scheduler_module._get_price_sync_interval_minutes, PRICE, "junk", 30),
            (scheduler_module._get_price_sync_interval_minutes, PRICE, "60", 60),
            (scheduler_module._get_full_sync_interval_days, FULL, "0", 1),
            (scheduler_module._get_full_sync_interval_days, FULL, "9999", 30),
        )
        for read, key, stored, expected in cases:
            with self.subTest(key=key, stored=stored):
                with self.Session() as db:
                    db.query(Setting).delete()
                    db.commit()
                self.store(key, stored)
                with patch("database.SessionLocal", self.Session):
                    self.assertEqual(read(), expected)
                self.assertEqual(self.stored(key), str(expected))

    def test_scheduled_jobs_use_the_clamped_values(self):
        from apscheduler.schedulers.background import BackgroundScheduler

        self.store(PRICE, "0")
        self.store(FULL, "-1")
        scheduler = BackgroundScheduler()
        with patch.object(scheduler_module, "scheduler", scheduler), \
                patch.object(scheduler, "start"), \
                patch("database.SessionLocal", self.Session), \
                patch("services.pokedex_backfill.startup_pokedex_backfill_enabled", return_value=False):
            scheduler_module.start_scheduler()
        jobs = {job.id: job for job in scheduler.get_jobs()}
        self.assertEqual(jobs["price_sync_job"].trigger.interval.total_seconds(), 15 * 60)
        self.assertEqual(jobs["full_sync_job"].trigger.interval.days, 1)

    def _start_and_get_jobs(self):
        from apscheduler.schedulers.background import BackgroundScheduler

        scheduler = BackgroundScheduler()
        with patch.object(scheduler_module, "scheduler", scheduler),                 patch.object(scheduler, "start"),                 patch("database.SessionLocal", self.Session),                 patch("services.pokedex_backfill.startup_pokedex_backfill_enabled", return_value=False):
            scheduler_module.start_scheduler()
        return {job.id: job for job in scheduler.get_jobs()}

    def _add_card(self):
        with self.Session() as db:
            db.add(Card(id="sv1-1_en", tcg_card_id="sv1-1", name="A", set_id="sv1", number="1", lang="en"))
            db.commit()

    def _log(self, sync_type, finished_ago, status="success"):
        finished = datetime.datetime.utcnow() - finished_ago
        with self.Session() as db:
            db.add(SyncLog(sync_type=sync_type, status=status, started_at=finished, finished_at=finished))
            db.commit()
        return finished

    @staticmethod
    def _until(job):
        return job.next_run_time.astimezone(datetime.timezone.utc).replace(tzinfo=None) - datetime.datetime.utcnow()

    def test_overdue_syncs_run_soon_after_a_short_startup_delay(self):
        self._add_card()
        self._store_intervals()
        self._log("full", datetime.timedelta(days=20))
        self._log("price", datetime.timedelta(days=2))
        jobs = self._start_and_get_jobs()
        for job_id in ("full_sync_job", "price_sync_job"):
            wait = self._until(jobs[job_id])
            self.assertGreater(wait, datetime.timedelta(minutes=1), job_id)
            self.assertLess(wait, datetime.timedelta(minutes=15), job_id)

    def test_recent_syncs_run_at_last_finish_plus_interval(self):
        self._add_card()
        self._store_intervals()
        full_done = self._log("full", datetime.timedelta(days=2))
        price_done = self._log("price", datetime.timedelta(minutes=10))
        jobs = self._start_and_get_jobs()
        for job_id, done, interval in (
            ("full_sync_job", full_done, datetime.timedelta(days=5)),
            ("price_sync_job", price_done, datetime.timedelta(minutes=60)),
        ):
            expected = done + interval
            actual = jobs[job_id].next_run_time.astimezone(datetime.timezone.utc).replace(tzinfo=None)
            self.assertLess(abs(actual - expected), datetime.timedelta(seconds=5), job_id)

    def test_failed_and_other_type_logs_do_not_count(self):
        self._add_card()
        self._store_intervals()
        self._log("full", datetime.timedelta(hours=1), status="error")
        self._log("price", datetime.timedelta(hours=1))  # a price run is not a full run
        jobs = self._start_and_get_jobs()
        self.assertLess(self._until(jobs["full_sync_job"]), datetime.timedelta(minutes=15))

    def test_no_log_with_cards_is_overdue(self):
        self._add_card()
        self._store_intervals()
        jobs = self._start_and_get_jobs()
        for job_id in ("full_sync_job", "price_sync_job"):
            wait = self._until(jobs[job_id])
            self.assertGreater(wait, datetime.timedelta(minutes=1), job_id)
            self.assertLess(wait, datetime.timedelta(minutes=15), job_id)

    def test_empty_catalogue_runs_full_sync_at_once_even_with_a_recent_log(self):
        self._store_intervals()
        self._log("full", datetime.timedelta(hours=1))
        jobs = self._start_and_get_jobs()
        self.assertLess(self._until(jobs["full_sync_job"]), datetime.timedelta(seconds=30))

    def test_a_changed_interval_moves_the_next_run(self):
        self._add_card()
        self.store(FULL, "2")
        self.store(PRICE, "30")
        full_done = self._log("full", datetime.timedelta(days=1))
        jobs = self._start_and_get_jobs()
        actual = jobs["full_sync_job"].next_run_time.astimezone(datetime.timezone.utc).replace(tzinfo=None)
        self.assertLess(abs(actual - (full_done + datetime.timedelta(days=2))), datetime.timedelta(seconds=5))

    def _store_intervals(self):
        self.store(FULL, "5")
        self.store(PRICE, "60")
