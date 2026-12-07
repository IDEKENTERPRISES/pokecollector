import unittest

try:
    from sqlalchemy import create_engine, event
    from sqlalchemy.orm import sessionmaker

    from api.binders import _binder_counts, get_binder_cards, get_binders
    from database import Base
    from models import Binder, BinderCard, Card, CollectionItem, User
    DEPS = True
except ModuleNotFoundError:
    DEPS = False


@unittest.skipUnless(DEPS, "FastAPI/SQLAlchemy are not installed")
class BinderListQueryTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(engine)
        self.engine = engine
        self.db = sessionmaker(bind=engine)()
        self.user = User(username="ash", hashed_password="x", role="trainer", is_active=True)
        self.other = User(username="misty", hashed_password="x", role="trainer", is_active=True)
        self.db.add_all([self.user, self.other])
        self.db.commit()
        self.cards = [
            Card(id=f"sv1-{n}_en", tcg_card_id=f"sv1-{n}", name=f"Card {n}", set_id="sv1", number=str(n), lang="en")
            for n in range(1, 5)
        ]
        # Another trainer's custom card: hidden from this user, so it must not be counted.
        self.hidden = Card(
            id="custom-x", name="Secret", set_id="custom", number="1", lang="en",
            is_custom=True, custom_owner_id=self.other.id,
        )
        self.db.add_all(self.cards + [self.hidden])
        self.db.commit()
        self.items = [
            CollectionItem(card_id=card.id, user_id=self.user.id, quantity=5, condition="NM", variant="Normal", lang="en")
            for card in self.cards
        ]
        self.db.add_all(self.items)
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def _binder(self, name, kind, rows):
        binder = Binder(name=name, user_id=self.user.id, binder_type=kind)
        self.db.add(binder)
        self.db.commit()
        for card_id, quantity, item_id in rows:
            self.db.add(BinderCard(binder_id=binder.id, card_id=card_id, collection_item_id=item_id, required_quantity=quantity))
        self.db.commit()
        return binder

    def test_list_counts_match_the_per_binder_rules(self):
        collection = self._binder("A", "collection", [(self.cards[0].id, 2, self.items[0].id), (self.cards[1].id, 3, self.items[1].id)])
        planned = self._binder("B", "wishlist", [(self.cards[0].id, 4, None), (self.hidden.id, 9, None)])
        deck = self._binder("C", "deck", [(self.cards[2].id, 2, None), (self.cards[2].id, 5, self.items[2].id)])
        empty = self._binder("D", "collection", [])

        result = {b.id: b for b in get_binders(current_user=self.user, db=self.db)}

        self.assertEqual(len(result), 4)
        for binder in (collection, planned, deck, empty):
            total, unique = _binder_counts(self.db, binder)
            self.assertEqual((result[binder.id].card_count, result[binder.id].unique_card_count), (total, unique))
        self.assertEqual((result[collection.id].card_count, result[collection.id].unique_card_count), (5, 2))
        # The other trainer's custom card is hidden; a deck counts plan rows only.
        self.assertEqual((result[planned.id].card_count, result[planned.id].unique_card_count), (4, 1))
        self.assertEqual((result[deck.id].card_count, result[deck.id].unique_card_count), (2, 1))
        self.assertEqual((result[empty.id].card_count, result[empty.id].unique_card_count), (0, 0))

    def _select_count(self):
        statements = []

        def count(conn, cursor, statement, *args):
            statements.append(statement)

        event.listen(self.engine, "before_cursor_execute", count)
        get_binders(current_user=self.user, db=self.db)
        event.remove(self.engine, "before_cursor_execute", count)
        return len([s for s in statements if s.lstrip().upper().startswith("SELECT")])

    def test_query_count_does_not_grow_with_the_number_of_binders(self):
        for n in range(2):
            self._binder(f"B{n}", "collection", [(self.cards[0].id, 1, self.items[0].id)])
        few = self._select_count()
        for n in range(2, 12):
            self._binder(f"B{n}", "collection", [(self.cards[0].id, 1, self.items[0].id)])
        self.assertEqual(self._select_count(), few)

    def test_legacy_entries_are_resolved_without_a_query_each(self):
        binder = self._binder("Legacy", "collection", [(card.id, 1, None) for card in self.cards])
        statements = []

        def count(conn, cursor, statement, *args):
            statements.append(statement)

        event.listen(self.engine, "before_cursor_execute", count)
        payload = get_binder_cards(binder.id, price_field="price_trend", current_user=self.user, db=self.db)
        event.remove(self.engine, "before_cursor_execute", count)
        self.assertEqual(len(payload["cards"]), 4)
        self.assertTrue(all(card["in_collection"] for card in payload["cards"]))
        collection_selects = [s for s in statements if "FROM collection" in s and "binder_cards" not in s]
        self.assertLessEqual(len(collection_selects), 4)


if __name__ == "__main__":
    unittest.main()
