"""Opt-in checks that need real PostgreSQL: the foreign keys of collection_additions and the backfill.

SQLite does not enforce foreign keys, so the delete behaviour is only proven here.
"""

import datetime
import os
import unittest
import uuid

try:
    from api.cards import delete_custom_card
    from api.collection import _upsert_collection_item, remove_from_collection
    from database import SessionLocal, backfill_collection_additions, init_db
    from models import Card, CollectionAddition, CollectionItem, User
    from schemas import CollectionItemCreate

    DEPS_AVAILABLE = True
except ModuleNotFoundError:
    DEPS_AVAILABLE = False


POSTGRES_TEST_ENABLED = (
    DEPS_AVAILABLE
    and os.environ.get("COLLECTION_ADD_POSTGRES_TEST") == "1"
    and os.environ.get("DATABASE_URL", "").startswith("postgresql")
)


@unittest.skipUnless(POSTGRES_TEST_ENABLED, "requires an isolated PostgreSQL test database")
class CollectionAdditionsPostgresTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        init_db()

    def setUp(self):
        self.prefix = f"additions-pg-{uuid.uuid4().hex[:12]}"
        self.db = SessionLocal()
        self.user = User(username=f"{self.prefix}-user", hashed_password="x", is_active=True)
        self.card = Card(
            id=f"{self.prefix}_en", tcg_card_id=self.prefix, name="Additions Test", set_id="addpg",
            number="1", lang="en", variants_normal=True,
        )
        self.db.add_all([self.user, self.card])
        self.db.commit()

    def tearDown(self):
        self.db.rollback()
        self.db.query(CollectionAddition).filter(CollectionAddition.user_id == self.user.id).delete()
        for item in self.db.query(CollectionItem).filter(CollectionItem.user_id == self.user.id):
            item.printing_detail_tags = []
            self.db.delete(item)
        self.db.flush()
        self.db.query(User).filter(User.id == self.user.id).delete()
        self.db.query(Card).filter(Card.id.like(f"{self.prefix}%")).delete(synchronize_session=False)
        self.db.commit()
        self.db.close()

    def add(self, card_id, quantity=1):
        _status, row = _upsert_collection_item(
            self.db, self.user, CollectionItemCreate(card_id=card_id, quantity=quantity))
        self.db.commit()
        return row

    def additions(self):
        return self.db.query(CollectionAddition).filter(CollectionAddition.user_id == self.user.id).all()

    def test_deleting_a_row_keeps_older_additions_with_a_null_row(self):
        row = self.add(self.card.id, 2)
        row_id = row.id
        self.db.query(CollectionAddition).update(
            {"added_at": datetime.datetime.utcnow() - datetime.timedelta(days=30)})
        self.db.commit()
        remove_from_collection(row_id, current_user=self.user, db=self.db)
        rows = self.additions()
        self.assertEqual([(a.quantity, a.collection_item_id) for a in rows], [(2, None)])

    def test_deleting_the_card_deletes_its_additions(self):
        custom = Card(
            id=f"custom-{self.prefix}", name="Mine", set_id="custom", number="1", lang="en", is_custom=True,
            custom_owner_id=self.user.id,
        )
        self.db.add(custom)
        self.db.commit()
        self.add(custom.id, 2)
        self.assertEqual(len(self.additions()), 1)
        delete_custom_card(custom.id, db=self.db, current_user=self.user)
        self.assertEqual(self.additions(), [])

    def test_a_raw_card_delete_cascades_to_additions(self):
        self.add(self.card.id, 1)
        self.db.query(CollectionItem).filter(CollectionItem.user_id == self.user.id).delete()
        self.db.commit()
        self.db.query(Card).filter(Card.id == self.card.id).delete()
        self.db.commit()
        self.assertEqual(self.additions(), [])

    def test_deleting_the_user_deletes_their_additions(self):
        self.add(self.card.id, 1)
        user_id = self.user.id
        self.db.query(CollectionItem).filter(CollectionItem.user_id == user_id).delete()
        self.db.commit()
        self.db.query(User).filter(User.id == user_id).delete()
        self.db.commit()
        self.assertEqual(
            self.db.query(CollectionAddition).filter(CollectionAddition.user_id == user_id).count(), 0)
        self.user = User(username=f"{self.prefix}-user2", hashed_password="x", is_active=True)
        self.db.add(self.user)
        self.db.commit()

    def test_the_backfill_runs_twice_without_double_counting(self):
        row = CollectionItem(
            card_id=self.card.id, user_id=self.user.id, quantity=4, variant="Normal", lang="en",
            added_at=datetime.datetime(2026, 2, 3, 4, 5),
        )
        self.db.add(row)
        self.db.commit()
        backfill_collection_additions()
        backfill_collection_additions()
        rows = self.additions()
        self.assertEqual([(a.quantity, a.source, a.collection_item_id) for a in rows], [(4, "backfill", row.id)])
