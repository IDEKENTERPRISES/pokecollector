"""Opt-in checks that need real PostgreSQL: row locks and the NaN fix-up."""

import concurrent.futures
import math
import os
import threading
import unittest
import uuid

try:
    from api.collection import add_to_collection
    from database import SessionLocal, init_db
    from models import Card, CollectionItem, PrintingDetailTag, User, WishlistItem
    from schemas import CollectionItemCreate

    DEPS_AVAILABLE = True
except ModuleNotFoundError:
    DEPS_AVAILABLE = False


POSTGRES_TEST_ENABLED = (
    DEPS_AVAILABLE
    and os.environ.get("COLLECTION_ADD_POSTGRES_TEST") == "1"
    and os.environ.get("DATABASE_URL", "").startswith("postgresql")
)


class _Request:
    def __init__(self, headers):
        self.headers = headers


@unittest.skipUnless(POSTGRES_TEST_ENABLED, "requires an isolated PostgreSQL test database")
class CollectionAddPostgresTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        init_db()

    def setUp(self):
        self.prefix = f"add-pg-{uuid.uuid4().hex}"
        db = SessionLocal()
        try:
            user = User(username=f"{self.prefix}-user", hashed_password="x", is_active=True)
            card = Card(
                id=f"{self.prefix}_en", tcg_card_id=self.prefix, name="Add Test", set_id="addpg",
                number="1", lang="en", variants_normal=True,
            )
            db.add_all([user, card])
            db.commit()
            self.user_id, self.card_id = user.id, card.id
        finally:
            db.close()

    def tearDown(self):
        db = SessionLocal()
        try:
            for item in db.query(CollectionItem).filter(CollectionItem.user_id == self.user_id):
                item.printing_detail_tags = []
                db.delete(item)
            db.flush()
            db.query(WishlistItem).filter(WishlistItem.user_id == self.user_id).delete()
            db.query(PrintingDetailTag).filter(PrintingDetailTag.user_id == self.user_id).delete()
            db.query(User).filter(User.id == self.user_id).delete()
            db.query(Card).filter(Card.id == self.card_id).delete()
            db.commit()
        finally:
            db.close()

    def _add_concurrently(self, workers=8, headers=None, **fields):
        start = threading.Barrier(workers)

        def add(_index):
            db = SessionLocal()
            try:
                user = db.query(User).filter(User.id == self.user_id).one()
                item = CollectionItemCreate(card_id=self.card_id, **fields)
                request = _Request({"Idempotency-Key": uuid.uuid4().hex}) if headers else None
                start.wait(timeout=30)
                add_to_collection(item, current_user=user, db=db, request=request)
            finally:
                db.close()

        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(add, range(workers)))

    def _quantities(self):
        db = SessionLocal()
        try:
            return [row.quantity for row in db.query(CollectionItem).filter(CollectionItem.user_id == self.user_id)]
        finally:
            db.close()

    def test_concurrent_adds_make_one_row_with_every_copy(self):
        for _round in range(3):
            self._add_concurrently()
        self.assertEqual(self._quantities(), [24])

    def test_concurrent_adds_with_printing_details_and_idempotency_keys(self):
        self._add_concurrently(headers=True, printing_details=["Stamp"], purchase_price=1.5)
        self._add_concurrently(headers=True, printing_details=["Stamp"], purchase_price=1.5)
        self.assertEqual(self._quantities(), [16])

    def test_startup_fixup_clears_stored_bad_amounts(self):
        db = SessionLocal()
        try:
            for price in (math.nan, math.inf, -math.inf, -1.0, 1e300, 2.5):
                db.add(CollectionItem(user_id=self.user_id, card_id=self.card_id, purchase_price=price))
            db.add(WishlistItem(user_id=self.user_id, card_id=self.card_id,
                                price_alert_above=math.nan, price_alert_below=1.0))
            db.commit()
        finally:
            db.close()

        init_db()

        db = SessionLocal()
        try:
            prices = [row.purchase_price for row in db.query(CollectionItem).filter(
                CollectionItem.user_id == self.user_id).order_by(CollectionItem.id)]
            self.assertEqual(prices, [None, None, None, None, None, 2.5])
            alert = db.query(WishlistItem).filter(WishlistItem.user_id == self.user_id).one()
            self.assertEqual((alert.price_alert_above, alert.price_alert_below), (None, 1.0))
        finally:
            db.close()


if __name__ == "__main__":
    unittest.main()
