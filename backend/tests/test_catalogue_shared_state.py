import datetime
import json
import unittest

try:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from fastapi import HTTPException

    from api.cards import create_custom_card, update_card_custom_image
    from api.settings import _get_user_settings
    from api.sets import MarkSetsSeenRequest, get_new_sets, get_set, get_sets, mark_sets_seen
    from database import Base
    from models import Card, Set, User, UserSetting
    from schemas import CardCustomCreate, CardCustomImageUpdate
    from services.new_sets import expire_new_sets, unseen_new_set_ids

    DEPS_AVAILABLE = True
except ModuleNotFoundError:
    DEPS_AVAILABLE = False


@unittest.skipUnless(DEPS_AVAILABLE, "Backend dependencies are not installed in this lightweight test environment")
class CatalogueSharedStateTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()

        joined = datetime.datetime(2026, 1, 1)
        self.admin = User(username="oak", hashed_password="x", role="admin", is_active=True, created_at=joined)
        self.ash = User(username="ash", hashed_password="x", role="trainer", is_active=True, created_at=joined)
        self.misty = User(username="misty", hashed_password="x", role="trainer", is_active=True, created_at=joined)
        detected = datetime.datetime(2026, 2, 1)
        self.db.add_all([
            self.admin, self.ash, self.misty,
            Set(id="sv1_en", tcg_set_id="sv1", name="One", lang="en", is_new=True, new_detected_at=detected),
            Set(id="sv2_en", tcg_set_id="sv2", name="Two", lang="en", is_new=True, new_detected_at=detected),
            Card(id="sv1-1_en", tcg_card_id="sv1-1", name="Sprigatito", set_id="sv1", number="1", lang="en"),
        ])
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def flags(self, user):
        return {s.id: s.is_new for s in get_sets(db=self.db, current_user=user, refresh=False, lang="en")}

    def test_old_new_sets_expire_and_seen_lists_are_pruned(self):
        old = self.db.get(Set, "sv1_en")
        old.new_detected_at = datetime.datetime(2026, 1, 1)
        self.db.add(UserSetting(user_id=self.ash.id, key="seen_new_sets", value=json.dumps(["sv1_en", "sv2_en"])))
        self.db.commit()
        now = datetime.datetime(2026, 3, 15)  # sv1 is 73 days old, sv2 33
        self.db.get(Set, "sv2_en").new_detected_at = datetime.datetime(2026, 2, 10)
        self.db.commit()
        self.assertEqual(expire_new_sets(self.db, now=now), 1)
        self.db.commit()
        self.assertFalse(self.db.get(Set, "sv1_en").is_new)
        self.assertTrue(self.db.get(Set, "sv2_en").is_new)
        row = self.db.query(UserSetting).filter_by(user_id=self.ash.id, key="seen_new_sets").one()
        self.assertEqual(json.loads(row.value), ["sv2_en"])
        # Inside the window nothing changes for trainers.
        self.assertEqual(expire_new_sets(self.db, now=now), 0)
        self.assertEqual(self.flags(self.misty), {"sv1_en": False, "sv2_en": True})

    def test_dismissing_new_sets_only_affects_the_caller(self):
        mark_sets_seen(MarkSetsSeenRequest(set_ids=["sv1_en"]), db=self.db, current_user=self.ash)

        self.assertEqual(self.flags(self.ash), {"sv1_en": False, "sv2_en": True})
        self.assertEqual(self.flags(self.misty), {"sv1_en": True, "sv2_en": True})
        self.assertFalse(get_set("sv1_en", db=self.db, current_user=self.ash).is_new)
        self.assertTrue(get_set("sv1_en", db=self.db, current_user=self.misty).is_new)
        self.assertEqual([s.id for s in get_new_sets(db=self.db, current_user=self.ash)], ["sv2_en"])
        self.db.commit()
        self.assertEqual(self.db.query(Set).filter(Set.is_new == True).count(), 2)

    def test_dismissals_add_up_and_mark_all_works(self):
        mark_sets_seen(MarkSetsSeenRequest(set_ids=["sv1_en"]), db=self.db, current_user=self.ash)
        mark_sets_seen(MarkSetsSeenRequest(set_ids=["sv2_en", "unknown"]), db=self.db, current_user=self.ash)
        mark_sets_seen(db=self.db, current_user=self.misty)

        self.assertEqual(unseen_new_set_ids(self.db, self.ash), set())
        self.assertEqual(unseen_new_set_ids(self.db, self.misty), set())
        self.assertEqual(unseen_new_set_ids(self.db, self.admin), {"sv1_en", "sv2_en"})
        self.assertNotIn("seen_new_sets", _get_user_settings(self.db, self.ash.id))

    def test_sets_found_before_an_account_existed_are_not_new_to_it(self):
        late = User(username="brock", hashed_password="x", role="trainer", is_active=True,
                    created_at=datetime.datetime(2026, 3, 1))
        self.db.add(late)
        self.db.commit()

        self.assertEqual(unseen_new_set_ids(self.db, late), set())

    def test_only_an_admin_can_change_the_manual_catalogue_image(self):
        card = self.db.get(Card, "sv1-1_en")
        card.custom_image_url = "https://example.com/kept.png"
        self.db.commit()

        for url in ("https://example.com/other.png", None):
            with self.assertRaises(HTTPException) as context:
                update_card_custom_image(
                    "sv1-1_en", CardCustomImageUpdate(custom_image_url=url), db=self.db, current_user=self.ash
                )
            self.assertEqual(context.exception.status_code, 403)
        self.assertEqual(self.db.get(Card, "sv1-1_en").custom_image_url, "https://example.com/kept.png")

        update_card_custom_image(
            "sv1-1_en", CardCustomImageUpdate(custom_image_url=None), db=self.db, current_user=self.admin
        )
        self.assertIsNone(self.db.get(Card, "sv1-1_en").custom_image_url)

    def test_a_custom_set_label_stays_on_the_card(self):
        created = create_custom_card(
            CardCustomCreate(name="Promo", set_id="My binder finds"), db=self.db, current_user=self.ash
        )

        self.assertEqual(created["set_id"], "My binder finds")
        self.assertEqual({s.id for s in self.db.query(Set).all()}, {"sv1_en", "sv2_en"})


if __name__ == "__main__":
    unittest.main()
