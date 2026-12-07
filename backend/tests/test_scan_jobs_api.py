import io
import datetime
import os
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

try:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from PIL import Image
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from api.scan_jobs import router
    from api.auth import get_current_user
    from database import Base, get_db
    from models import Card, CollectionItem, ImageCache, ScanJob, ScanJobItem, User, UserSetting
    from services.scan_candidate_images import cache_key_for
    from services.scan_providers import scanner_capability_proof
    from services.scan_storage import resolve_scan_path

    DEPS_AVAILABLE = True
except ModuleNotFoundError:
    DEPS_AVAILABLE = False


def _jpeg_bytes():
    image = Image.new("RGB", (80, 112), "#d92828")
    output = io.BytesIO()
    image.save(output, format="JPEG")
    return output.getvalue()


@unittest.skipUnless(DEPS_AVAILABLE, "Scanner API dependencies are not installed")
class ScanJobsApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {"SCAN_UPLOAD_DIR": self.temp_dir.name})
        self.env.start()
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine)
        self.db = self.Session()
        self.user = User(username="scan-api-owner", hashed_password="x", is_active=True)
        self.other_user = User(username="scan-api-other", hashed_password="x", is_active=True)
        self.db.add_all([self.user, self.other_user])
        self.db.commit()

        app = FastAPI()
        app.include_router(router, prefix="/api/cards")

        def override_db():
            yield self.db

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[get_current_user] = lambda: self.user
        self.app = app
        self.client = TestClient(app)

    def tearDown(self):
        self.client.close()
        self.db.close()
        self.engine.dispose()
        self.env.stop()
        self.temp_dir.cleanup()

    def _enqueue(self):
        with patch("api.recognize.get_gemini_key", return_value="secret-key"), \
                patch("api.scan_jobs.drain_scan_queue", new=AsyncMock(return_value=0)):
            response = self.client.post(
                "/api/cards/recognize/jobs",
                files={"files": ("private-name.jpg", _jpeg_bytes(), "image/jpeg")},
            )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_enqueue_list_detail_and_authenticated_image(self):
        created = self._enqueue()
        job_id = created["id"]

        listed = self.client.get("/api/cards/recognize/jobs")
        self.assertEqual(listed.status_code, 200)
        self.assertEqual([job["id"] for job in listed.json()["jobs"]], [job_id])
        self.assertEqual(listed.json()["jobs"][0]["active"], 1)
        self.assertEqual(listed.json()["jobs"][0]["attention"], 0)

        detail = self.client.get(f"/api/cards/recognize/jobs/{job_id}")
        self.assertEqual(detail.status_code, 200)
        item = detail.json()["items"][0]
        self.assertTrue(item["has_image"])
        self.assertNotIn("private-name", self.db.get(ScanJobItem, item["id"]).image_path)

        image = self.client.get(
            f"/api/cards/recognize/jobs/{job_id}/items/{item['id']}/image"
        )
        self.assertEqual(image.status_code, 200)
        self.assertEqual(image.content[:2], b"\xff\xd8")

    def test_retry_schedule_is_exposed_in_list_and_detail_payloads(self):
        created = self._enqueue()
        retry_at = datetime.datetime.utcnow() + datetime.timedelta(minutes=30)
        item = self.db.query(ScanJobItem).filter(ScanJobItem.job_id == created["id"]).one()
        item.status = "retrying"
        item.next_attempt_at = retry_at
        item.retry_reason = "daily_quota"
        self.db.commit()

        listed_job = self.client.get("/api/cards/recognize/jobs").json()["jobs"][0]
        detail_item = self.client.get(
            f"/api/cards/recognize/jobs/{created['id']}"
        ).json()["items"][0]

        self.assertEqual(listed_job["next_retry_at"], retry_at.isoformat())
        self.assertEqual(listed_job["retry_reason"], "daily_quota")
        self.assertEqual(detail_item["next_attempt_at"], retry_at.isoformat())
        self.assertEqual(detail_item["retry_reason"], "daily_quota")

    def test_other_user_cannot_access_job_or_photo(self):
        created = self._enqueue()
        item = self.db.query(ScanJobItem).filter(ScanJobItem.job_id == created["id"]).one()
        self.app.dependency_overrides[get_current_user] = lambda: self.other_user

        self.assertEqual(
            self.client.get(f"/api/cards/recognize/jobs/{created['id']}").status_code,
            404,
        )
        self.assertEqual(
            self.client.get(
                f"/api/cards/recognize/jobs/{created['id']}/items/{item.id}/image"
            ).status_code,
            404,
        )

    def test_enqueue_preserves_order_and_never_composites(self):
        with patch("api.recognize.get_gemini_key", return_value="secret-key"), \
                patch("api.scan_jobs.drain_scan_queue", new=AsyncMock(return_value=0)):
            response = self.client.post(
                "/api/cards/recognize/jobs",
                data={"individual_positions": "[1]"},
                files=[
                    ("files", ("first.jpg", _jpeg_bytes(), "image/jpeg")),
                    ("files", ("second.jpg", _jpeg_bytes(), "image/jpeg")),
                    ("files", ("third.jpg", _jpeg_bytes(), "image/jpeg")),
                ],
            )

        self.assertEqual(response.status_code, 200, response.text)
        items = self.db.query(ScanJobItem).order_by(ScanJobItem.position).all()
        self.assertEqual([item.position for item in items], [0, 1, 2])
        self.assertEqual([item.batch_mode for item in items], [False, False, False])

    def test_single_photo_is_always_individual(self):
        created = self._enqueue()
        item = self.db.query(ScanJobItem).filter(ScanJobItem.job_id == created["id"]).one()
        self.assertFalse(item.batch_mode)

    def test_degraded_capability_forces_every_photo_individual(self):
        # A composite needs the same multi-image capability visual
        # verification does. A provider proven only single-image-capable
        # cannot read several cards out of one grid reliably either, so the
        # server must not composite for it even when the client asks to.
        model = "vision-model"
        env = {
            "OPENAI_SCANNER_ENABLED": "true",
            "OPENAI_MODEL": model,
            "OPENAI_BASE_URL": "http://endpoint:11434/v1",
            "OPENAI_API_KEY_REQUIRED": "false",
        }
        with patch.dict(os.environ, env):
            proof = scanner_capability_proof("openai", model, "degraded")
        self.db.add_all([
            UserSetting(user_id=self.user.id, key="scanner_provider", value="openai"),
            UserSetting(user_id=self.user.id, key="scanner_model_openai", value=model),
            UserSetting(
                user_id=self.user.id,
                key="scanner_capability_openai",
                value=proof,
            ),
        ])
        self.db.commit()

        with patch.dict(os.environ, env), patch(
            "api.scan_jobs.drain_scan_queue", new=AsyncMock(return_value=0)
        ):
            response = self.client.post(
                "/api/cards/recognize/jobs",
                # Client claims nothing is individual — the server must
                # override this, not trust it.
                data={"individual_positions": "[]"},
                files=[
                    ("files", ("first.jpg", _jpeg_bytes(), "image/jpeg")),
                    ("files", ("second.jpg", _jpeg_bytes(), "image/jpeg")),
                    ("files", ("third.jpg", _jpeg_bytes(), "image/jpeg")),
                ],
            )

        self.assertEqual(response.status_code, 200, response.text)
        items = self.db.query(ScanJobItem).order_by(ScanJobItem.position).all()
        self.assertEqual([item.batch_mode for item in items], [False, False, False])

    def test_endpoint_change_blocks_enqueue_before_upload_is_persisted(self):
        model = "vision-model"
        first = {
            "OPENAI_SCANNER_ENABLED": "true",
            "OPENAI_MODEL": model,
            "OPENAI_BASE_URL": "http://endpoint-a:11434/v1",
        }
        second = {**first, "OPENAI_BASE_URL": "http://endpoint-b:11434/v1"}
        with patch.dict(os.environ, first):
            proof = scanner_capability_proof("openai", model, "full")
        self.db.add_all([
            UserSetting(user_id=self.user.id, key="scanner_provider", value="openai"),
            UserSetting(user_id=self.user.id, key="scanner_model_openai", value=model),
            UserSetting(
                user_id=self.user.id,
                key="scanner_capability_openai",
                value=proof,
            ),
        ])
        self.db.commit()

        with patch.dict(os.environ, second), patch(
            "api.scan_jobs.drain_scan_queue", new=AsyncMock(return_value=0)
        ) as drain:
            response = self.client.post(
                "/api/cards/recognize/jobs",
                files={"files": ("card.jpg", _jpeg_bytes(), "image/jpeg")},
            )

        self.assertEqual(response.status_code, 409)
        self.assertIn("Test and save", response.json()["detail"])
        self.assertEqual(self.db.query(ScanJob).count(), 0)
        drain.assert_not_awaited()

    def test_disabled_selected_provider_blocks_enqueue_before_upload_is_persisted(self):
        self.db.add(
            UserSetting(
                user_id=self.user.id,
                key="scanner_provider",
                value="openai",
            )
        )
        self.db.commit()

        with patch.dict(os.environ, {"OPENAI_SCANNER_ENABLED": "false"}), patch(
            "api.scan_jobs.drain_scan_queue", new=AsyncMock(return_value=0)
        ) as drain:
            response = self.client.post(
                "/api/cards/recognize/jobs",
                files={"files": ("card.jpg", _jpeg_bytes(), "image/jpeg")},
            )

        self.assertEqual(response.status_code, 409)
        self.assertIn("no longer enabled", response.json()["detail"])
        self.assertEqual(self.db.query(ScanJob).count(), 0)
        drain.assert_not_awaited()

    def test_resolve_deletes_photo_and_removes_fully_handled_job_from_inbox(self):
        created = self._enqueue()
        item = self.db.query(ScanJobItem).filter(ScanJobItem.job_id == created["id"]).one()
        stored = resolve_scan_path(item.image_path)
        item.status = "done"
        item.matches = [{"id": "card-1"}]
        self.db.commit()

        response = self.client.post(
            f"/api/cards/recognize/jobs/{created['id']}/items/{item.id}/resolve"
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["resolved"])
        self.assertFalse(stored.exists())
        self.assertEqual(self.client.get("/api/cards/recognize/jobs").json()["jobs"], [])

    def test_resolve_labels_diagnostics_only_with_a_returned_candidate(self):
        created = self._enqueue()
        item = self.db.query(ScanJobItem).filter(ScanJobItem.job_id == created["id"]).one()
        item.status = "done"
        item.matches = [{"id": "card-1_en", "tcg_card_id": "card-1"}]
        self.db.commit()

        with patch("services.scan_trace.record_ground_truth", return_value=1) as label:
            response = self.client.post(
                f"/api/cards/recognize/jobs/{created['id']}/items/{item.id}/resolve",
                json={"card_id": "card-1"},
            )

        self.assertEqual(response.status_code, 200, response.text)
        label.assert_called_once_with(self.user.id, created["id"], item.id, "card-1")

    def _manual_item(self, *, matches, status="done"):
        created = self._enqueue()
        item = self.db.query(ScanJobItem).filter(ScanJobItem.job_id == created["id"]).one()
        item.status = status
        item.matches = matches
        self.db.add(Card(id="other-9_en", tcg_card_id="other-9", name="Eevee", number="9", lang="en", is_custom=False))
        self.db.commit()
        payload = {
            "confirmed_card_id": "other-9", "card_id": "other-9_en", "quantity": 1,
            "condition": "NM", "variant": "Normal", "lang": "en", "purchase_price": None,
            "manual_search": True,
        }
        return created, item, payload

    def test_manual_search_adds_a_card_that_was_not_a_candidate(self):
        created, item, payload = self._manual_item(matches=[{"id": "card-1_en", "tcg_card_id": "card-1"}])
        stored = resolve_scan_path(item.image_path)
        with patch("services.scan_trace.record_ground_truth", return_value=1) as label:
            response = self.client.post(
                f"/api/cards/recognize/jobs/{created['id']}/items/{item.id}/resolve-and-add", json=payload,
            )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.db.query(CollectionItem).one().card_id, "other-9_en")
        self.assertTrue(response.json()["item"]["resolved"])
        self.assertFalse(stored.exists())
        label.assert_called_once_with(
            self.user.id, created["id"], item.id, "other-9",
            manual=True, had_matches=True, lang="en",
        )

    def test_side_effect_failures_after_the_commit_do_not_fail_the_request(self):
        created, item, payload = self._manual_item(matches=None, status="failed")
        with patch("services.scan_trace.record_ground_truth", side_effect=RuntimeError("boom")),                 patch("services.scan_trace.record_manual_trace", side_effect=RuntimeError("boom")),                 patch("api.scan_jobs.delete_scan_image", side_effect=OSError("boom")):
            response = self.client.post(
                f"/api/cards/recognize/jobs/{created['id']}/items/{item.id}/resolve-and-add", json=payload,
            )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()["item"]["resolved"])
        self.assertEqual(self.db.query(CollectionItem).one().card_id, "other-9_en")

    def test_manual_search_on_a_scan_with_no_result_records_a_trace_with_the_photo(self):
        created, item, payload = self._manual_item(matches=None, status="failed")
        with patch("services.scan_trace.record_ground_truth", return_value=0) as label, \
                patch("services.scan_trace.record_manual_trace", return_value=True) as stub:
            response = self.client.post(
                f"/api/cards/recognize/jobs/{created['id']}/items/{item.id}/resolve-and-add", json=payload,
            )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(label.call_args.kwargs["had_matches"], False)
        stub.assert_called_once()
        self.assertEqual(stub.call_args.args[4], "other-9")
        self.assertEqual(stub.call_args.kwargs["image_bytes"][:2], b"\xff\xd8")

    def test_a_card_outside_the_candidates_is_refused_without_manual_search(self):
        created, item, payload = self._manual_item(matches=[{"id": "card-1_en", "tcg_card_id": "card-1"}])
        payload["manual_search"] = False
        response = self.client.post(
            f"/api/cards/recognize/jobs/{created['id']}/items/{item.id}/resolve-and-add", json=payload,
        )
        self.assertEqual(response.status_code, 422)

    def test_manual_search_must_submit_the_confirmed_card(self):
        created, item, payload = self._manual_item(matches=None, status="failed")
        payload["confirmed_card_id"] = "someone-else"
        response = self.client.post(
            f"/api/cards/recognize/jobs/{created['id']}/items/{item.id}/resolve-and-add", json=payload,
        )
        self.assertEqual(response.status_code, 422)
        self.assertFalse(self.db.get(ScanJobItem, item.id).resolved)

    def test_a_scan_still_recognising_cannot_be_added_by_search(self):
        created, item, payload = self._manual_item(matches=None, status="processing")
        response = self.client.post(
            f"/api/cards/recognize/jobs/{created['id']}/items/{item.id}/resolve-and-add", json=payload,
        )
        self.assertEqual(response.status_code, 409)

    def test_a_job_can_hold_more_than_fifty_photos(self):
        files = [("files", (f"p{i}.jpg", _jpeg_bytes(), "image/jpeg")) for i in range(55)]
        with patch("api.recognize.get_gemini_key", return_value="secret-key"), \
                patch("api.scan_jobs.drain_scan_queue", new=AsyncMock(return_value=0)):
            response = self.client.post("/api/cards/recognize/jobs", files=files)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["total"], 55)

    def test_queue_is_one_oldest_first_list_across_jobs_with_no_cap(self):
        now = datetime.datetime.utcnow()
        for job_number in range(9):
            job = ScanJob(user_id=self.user.id, status="done", created_at=now + datetime.timedelta(minutes=job_number),
                          updated_at=now, expires_at=now + datetime.timedelta(days=14))
            self.db.add(job)
            self.db.flush()
            for position in range(7):
                self.db.add(ScanJobItem(
                    job_id=job.id, user_id=self.user.id, position=position, image_path=None, content_type="image/jpeg",
                    byte_size=1, batch_mode=True, status="done" if position else "processing", resolved=False, attempts=0,
                ))
        other_job = ScanJob(user_id=self.other_user.id, status="done", created_at=now, updated_at=now, expires_at=now + datetime.timedelta(days=14))
        self.db.add(other_job)
        self.db.flush()
        self.db.add(ScanJobItem(job_id=other_job.id, user_id=self.other_user.id, position=0, content_type="image/jpeg",
                                byte_size=1, batch_mode=False, status="done", resolved=False, attempts=0))
        self.db.add(ScanJobItem(job_id=job.id, user_id=self.user.id, position=99, content_type="image/jpeg",
                                byte_size=1, batch_mode=False, status="done", resolved=True, attempts=0))
        self.db.commit()

        body = self.client.get("/api/cards/recognize/queue").json()
        self.assertEqual(body["total"], 63)
        self.assertEqual(len(body["items"]), 63)
        self.assertEqual(body["counts"], {"ready": 54, "failed": 0, "processing": 9, "waiting": 0})
        job_ids = [item["job_id"] for item in body["items"]]
        self.assertEqual(job_ids, sorted(job_ids))
        self.assertTrue(all(item["resolved"] is False for item in body["items"]))
        page = self.client.get("/api/cards/recognize/queue", params={"limit": 10, "offset": 60}).json()
        self.assertEqual([item["id"] for item in page["items"]], [item["id"] for item in body["items"][60:70]])
        self.assertEqual(len(self.client.get("/api/cards/recognize/jobs").json()["jobs"]), 9)

    def test_resolve_rejects_an_already_handled_item(self):
        created = self._enqueue()
        item = self.db.query(ScanJobItem).filter(ScanJobItem.job_id == created["id"]).one()
        item.status = "done"
        item.resolved = True
        item.matches = [{"id": "card-1_en", "tcg_card_id": "card-1"}]
        self.db.commit()

        with patch("services.scan_trace.record_ground_truth") as label:
            response = self.client.post(
                f"/api/cards/recognize/jobs/{created['id']}/items/{item.id}/resolve",
                json={"card_id": "card-1"},
            )

        self.assertEqual(response.status_code, 409)
        self.assertIn("already", response.json()["detail"])
        label.assert_not_called()

    def test_atomic_add_and_resolve_cannot_increment_twice(self):
        created = self._enqueue()
        item = self.db.query(ScanJobItem).filter(ScanJobItem.job_id == created["id"]).one()
        stored = resolve_scan_path(item.image_path)
        item.status = "done"
        item.matches = [{"id": "card-1_en", "tcg_card_id": "card-1"}]
        self.db.add(Card(
            id="card-1_en",
            tcg_card_id="card-1",
            name="Pikachu",
            number="1",
            lang="en",
            is_custom=False,
        ))
        self.db.commit()
        payload = {
            "confirmed_card_id": "card-1",
            "card_id": "card-1_en",
            "quantity": 2,
            "condition": "NM",
            "variant": "Normal",
            "lang": "en",
            "purchase_price": None,
        }

        with patch("services.scan_trace.record_ground_truth", return_value=1) as label:
            first = self.client.post(
                f"/api/cards/recognize/jobs/{created['id']}/items/{item.id}/resolve-and-add",
                json=payload,
            )
            duplicate = self.client.post(
                f"/api/cards/recognize/jobs/{created['id']}/items/{item.id}/resolve-and-add",
                json=payload,
            )

        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(first.json()["collection_item"]["quantity"], 2)
        self.assertTrue(first.json()["item"]["resolved"])
        self.assertEqual(duplicate.status_code, 409, duplicate.text)
        self.assertEqual(self.db.query(CollectionItem).one().quantity, 2)
        self.assertFalse(stored.exists())
        label.assert_called_once_with(
            self.user.id, created["id"], item.id, "card-1",
            manual=False, had_matches=True, lang="en",
        )

    def test_resolve_rejects_ground_truth_outside_the_returned_candidates(self):
        created = self._enqueue()
        item = self.db.query(ScanJobItem).filter(ScanJobItem.job_id == created["id"]).one()
        item.status = "done"
        item.matches = [{"id": "card-1_en", "tcg_card_id": "card-1"}]
        self.db.commit()

        response = self.client.post(
            f"/api/cards/recognize/jobs/{created['id']}/items/{item.id}/resolve",
            json={"card_id": "different-card"},
        )

        self.assertEqual(response.status_code, 422)
        self.assertFalse(self.db.get(ScanJobItem, item.id).resolved)

    def test_failed_photo_is_retained_and_retry_resets_it(self):
        created = self._enqueue()
        item = self.db.query(ScanJobItem).filter(ScanJobItem.job_id == created["id"]).one()
        stored = resolve_scan_path(item.image_path)
        item.status = "failed"
        item.attempts = 3
        item.error = "unreadable"
        self.db.commit()

        with patch("api.scan_jobs.drain_scan_queue", new=AsyncMock(return_value=0)):
            response = self.client.post(
                f"/api/cards/recognize/jobs/{created['id']}/items/{item.id}/retry"
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "pending")
        self.assertEqual(response.json()["attempts"], 0)
        self.assertTrue(stored.exists())

    def test_try_now_releases_a_scan_waiting_for_the_scanner(self):
        created = self._enqueue()
        item = self.db.query(ScanJobItem).filter(ScanJobItem.job_id == created["id"]).one()
        item.status = "retrying"
        item.retry_reason = "scanner_unreachable"
        item.next_attempt_at = None
        self.db.commit()
        url = f"/api/cards/recognize/jobs/{created['id']}/items/{item.id}/retry"

        # Still switched off: the scan keeps waiting.
        with patch("api.scan_jobs.endpoint_reachable", new=AsyncMock(return_value=False)):
            still = self.client.post(url)
        self.assertEqual(still.status_code, 200)
        self.assertEqual(still.json()["status"], "retrying")
        self.assertEqual(still.json()["retry_reason"], "scanner_unreachable")

        with patch("api.scan_jobs.endpoint_reachable", new=AsyncMock(return_value=True)),                 patch("api.scan_jobs.drain_scan_queue", new=AsyncMock(return_value=0)):
            response = self.client.post(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "pending")
        self.assertIsNone(response.json()["retry_reason"])

    def test_try_now_accepts_an_ordinary_retrying_scan(self):
        created = self._enqueue()
        item = self.db.query(ScanJobItem).filter(ScanJobItem.job_id == created["id"]).one()
        item.status = "retrying"
        item.next_attempt_at = datetime.datetime.utcnow() + datetime.timedelta(hours=5)
        self.db.commit()
        with patch("api.scan_jobs.drain_scan_queue", new=AsyncMock(return_value=0)):
            response = self.client.post(
                f"/api/cards/recognize/jobs/{created['id']}/items/{item.id}/retry"
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "pending")

    def test_deleting_job_removes_database_rows_and_photo_directory(self):
        created = self._enqueue()
        item = self.db.query(ScanJobItem).filter(ScanJobItem.job_id == created["id"]).one()
        job_dir = resolve_scan_path(item.image_path).parent

        response = self.client.delete(f"/api/cards/recognize/jobs/{created['id']}")

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(self.db.get(ScanJob, created["id"]))
        self.assertFalse(job_dir.exists())

    def test_resolved_items_remain_in_detail_payload_for_the_collapsed_row(self):
        # The review page collapses a resolved item to a compact row instead
        # of it disappearing; that only works if the detail endpoint still
        # returns it. The separate jobs *list* endpoint is unaffected and
        # keeps filtering fully-resolved jobs out of the inbox.
        created = self._enqueue()
        item = self.db.query(ScanJobItem).filter(ScanJobItem.job_id == created["id"]).one()
        item.status = "done"
        item.matches = [{"id": "card-1_en", "tcg_card_id": "card-1"}]
        self.db.commit()

        self.client.post(f"/api/cards/recognize/jobs/{created['id']}/items/{item.id}/resolve")

        detail = self.client.get(f"/api/cards/recognize/jobs/{created['id']}")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual([row["id"] for row in detail.json()["items"]], [item.id])
        self.assertTrue(detail.json()["items"][0]["resolved"])

    def test_candidate_image_serves_from_cache_without_fetching(self):
        created = self._enqueue()
        item = self.db.query(ScanJobItem).filter(ScanJobItem.job_id == created["id"]).one()
        item.matches = [{"id": "card-1_en", "tcg_card_id": "card-1", "image_hd": "https://assets.tcgdex.net/en/x/1/1/high.webp"}]
        self.db.commit()
        self.db.add(ImageCache(
            image_key=cache_key_for("https://assets.tcgdex.net/en/x/1/1/high.webp"),
            data=b"cached-bytes",
            content_type="image/webp",
        ))
        self.db.commit()

        # No network mocking here on purpose: a cache hit must resolve without
        # ever reaching out over the network, so if this test needed an httpx
        # mock to pass it would mean the endpoint fetched instead of reading
        # the cache.
        response = self.client.get(
            f"/api/cards/recognize/jobs/{created['id']}/items/{item.id}/candidates/0/image"
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"cached-bytes")
        self.assertEqual(response.headers["content-type"], "image/webp")

    def test_candidate_image_fetches_and_caches_on_a_cold_miss(self):
        created = self._enqueue()
        item = self.db.query(ScanJobItem).filter(ScanJobItem.job_id == created["id"]).one()
        item.matches = [{"id": "card-1_en", "tcg_card_id": "card-1", "image": "https://assets.tcgdex.net/en/x/1/1/low.webp"}]
        self.db.commit()

        with patch(
            "api.scan_jobs.fetch_and_cache_candidate_image",
            new=AsyncMock(return_value=(b"fresh-bytes", "image/webp")),
        ) as fetch:
            response = self.client.get(
                f"/api/cards/recognize/jobs/{created['id']}/items/{item.id}/candidates/0/image"
            )
            fetch.assert_awaited_once()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"fresh-bytes")

    def test_candidate_image_out_of_range_index_is_404(self):
        created = self._enqueue()
        item = self.db.query(ScanJobItem).filter(ScanJobItem.job_id == created["id"]).one()
        item.matches = [{"id": "card-1_en", "tcg_card_id": "card-1", "image": "https://assets.tcgdex.net/en/x/1/1/low.webp"}]
        self.db.commit()

        response = self.client.get(
            f"/api/cards/recognize/jobs/{created['id']}/items/{item.id}/candidates/5/image"
        )
        self.assertEqual(response.status_code, 404)

    def test_other_user_cannot_fetch_candidate_image(self):
        created = self._enqueue()
        item = self.db.query(ScanJobItem).filter(ScanJobItem.job_id == created["id"]).one()
        item.matches = [{"id": "card-1_en", "tcg_card_id": "card-1", "image": "https://assets.tcgdex.net/en/x/1/1/low.webp"}]
        self.db.commit()
        self.app.dependency_overrides[get_current_user] = lambda: self.other_user

        self.assertEqual(
            self.client.get(
                f"/api/cards/recognize/jobs/{created['id']}/items/{item.id}/candidates/0/image"
            ).status_code,
            404,
        )


if __name__ == "__main__":
    unittest.main()
