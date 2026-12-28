"""The dated record of card additions (collection_additions) and everything that reads it."""

import datetime
import unittest
from unittest.mock import patch

try:
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    import database
    from api.auth import delete_user
    from api.cards import delete_custom_card, migrate_custom_card
    from api.collection import _upsert_collection_item, remove_from_collection, update_collection_item
    from api.trades import create_trade, update_trade
    from database import Base, backfill_collection_additions
    from models import (
        Card, CollectionAddition, CollectionItem, CustomCardMatch, ProgressState, Set, User, UserEvent,
    )
    from schemas import (
        CollectionItemCreate, CollectionItemUpdate, TradeCreate, TradeIncomingItemCreate,
        TradeIncomingItemUpdate, TradeOutgoingItemCreate, TradeUpdate,
    )
    from services import data_wipe, recap
    from services.collection_additions import remove_recent_additions
    from services.progress.evaluator import evaluate_user
    from services.progress.quests import check_quests
    DEPS_AVAILABLE = True
except ModuleNotFoundError:
    DEPS_AVAILABLE = False

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None

NOW = datetime.datetime(2026, 3, 4, 12, 0)  # a Wednesday; the week is 2 to 8 March


def _card(card_id, price=1.0, set_id="tst", **extra):
    return Card(
        id=f"{card_id}_en", tcg_card_id=card_id, name=card_id.title(), set_id=set_id, number=card_id[-3:],
        lang="en", is_custom=False, price_trend=price, price_market=price, variants_normal=True, **extra,
    )


@unittest.skipUnless(DEPS_AVAILABLE, "FastAPI/SQLAlchemy are not installed")
class AdditionsBase(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()
        self.user = User(username="ash", hashed_password="x", role="trainer", is_active=True)
        self.admin = User(username="oak", hashed_password="x", role="admin", is_active=True)
        self.db.add_all([
            self.user, self.admin,
            Set(id="tst_en", tcg_set_id="tst", name="Test Set", lang="en", total=3),
            _card("tst-001", 5.0), _card("tst-002", 5.0), _card("tst-003", 5.0),
            _card("big-001", 30.0, set_id="big"),
        ])
        self.db.commit()

    def tearDown(self):
        self.db.close()

    # -- helpers --
    def add(self, card="tst-001", quantity=1, user=None, **fields):
        _status, row = _upsert_collection_item(
            self.db, user or self.user, CollectionItemCreate(card_id=f"{card}_en", quantity=quantity, **fields),
        )
        self.db.commit()
        return row

    def additions(self, user=None, **filters):
        query = self.db.query(CollectionAddition).filter(CollectionAddition.user_id == (user or self.user).id)
        for key, value in filters.items():
            query = query.filter(getattr(CollectionAddition, key) == value)
        return query.order_by(CollectionAddition.id).all()

    def total(self, **filters):
        return sum(a.quantity for a in self.additions(**filters))

    def date_additions(self, when, **filters):
        for addition in self.additions(**filters):
            addition.added_at = when
        self.db.commit()

    def update(self, item, **fields):
        return update_collection_item(item.id, CollectionItemUpdate(**fields), current_user=self.user, db=self.db)


class RecordingTests(AdditionsBase):
    def test_new_row_and_merged_add_each_get_an_addition(self):
        row = self.add(quantity=2)
        self.add(quantity=3)
        self.assertEqual(self.db.query(CollectionItem).count(), 1)
        self.assertEqual(self.db.get(CollectionItem, row.id).quantity, 5)
        self.assertEqual([a.quantity for a in self.additions()], [2, 3])
        self.assertTrue(all(a.collection_item_id == row.id and a.source == "add" for a in self.additions()))
        self.assertTrue(all(a.acquired_at is None for a in self.additions()))

    def test_raising_the_quantity_adds_the_difference(self):
        row = self.add(quantity=2)
        self.update(row, quantity=5)
        self.assertEqual(self.total(), 5)
        self.assertEqual(self.additions()[-1].source, "edit")
        self.assertEqual(self.additions()[-1].quantity, 3)

    def test_the_scanner_source_is_kept(self):
        _status, row = _upsert_collection_item(
            self.db, self.user, CollectionItemCreate(card_id="tst-001_en"), source="scan")
        self.db.commit()
        self.assertEqual(self.additions()[0].source, "scan")


class CorrectionTests(AdditionsBase):
    def test_lowering_the_quantity_takes_recent_additions_off_newest_first(self):
        row = self.add(quantity=2)
        self.add(quantity=1)
        self.update(row, quantity=2)
        self.assertEqual([a.quantity for a in self.additions()], [2])

    def test_lowering_leaves_additions_older_than_a_week(self):
        row = self.add(quantity=2)
        self.add(quantity=1)
        self.date_additions(datetime.datetime.utcnow() - datetime.timedelta(days=8))
        self.update(row, quantity=1)
        self.assertEqual(self.total(), 3)

    def test_the_window_applies_per_addition(self):
        row = self.add(quantity=2)
        self.date_additions(datetime.datetime.utcnow() - datetime.timedelta(days=30))
        self.add(quantity=2)  # today
        self.update(row, quantity=1)  # three copies removed, but only today's two can come off
        self.assertEqual(sorted(a.quantity for a in self.additions()), [2])

    def test_deleting_a_row_removes_recent_additions_and_detaches_old_ones(self):
        old = self.add("tst-001", quantity=2)
        self.date_additions(datetime.datetime.utcnow() - datetime.timedelta(days=20), collection_item_id=old.id)
        recent = self.add("tst-002", quantity=3)
        old_id, recent_id = old.id, recent.id
        remove_from_collection(recent_id, current_user=self.user, db=self.db)
        remove_from_collection(old_id, current_user=self.user, db=self.db)
        rows = self.additions()
        self.assertEqual([(a.card_id, a.quantity, a.collection_item_id) for a in rows], [("tst-001_en", 2, None)])

    def test_remove_recent_additions_never_goes_below_what_exists(self):
        row = self.add(quantity=1)
        self.assertEqual(remove_recent_additions(self.db, row.id, 5), 1)
        self.assertEqual(self.additions(), [])


class AcquiredAtAndIdentityTests(AdditionsBase):
    def test_acquired_at_is_set_on_existing_additions_and_cleared(self):
        row = self.add(quantity=1)
        self.add(quantity=1)
        self.update(row, acquired_at=datetime.datetime(2024, 5, 6))
        self.assertEqual({a.acquired_at for a in self.additions()}, {datetime.datetime(2024, 5, 6)})
        self.add(quantity=1)  # a later merged add starts with no date
        self.assertIsNone(self.additions()[-1].acquired_at)
        self.update(row, acquired_at=None)
        self.assertEqual({a.acquired_at for a in self.additions()}, {None})

    def test_variant_change_updates_the_additions(self):
        row = self.add(quantity=2)
        self.update(row, variant="Holo")
        self.assertEqual({a.variant for a in self.additions()}, {"Holo"})


class CustomCardTests(AdditionsBase):
    def make_custom(self):
        custom = Card(
            id="custom-1", name="Mine", set_id="custom", number="1", lang="en", is_custom=True,
            custom_owner_id=self.user.id,
        )
        self.db.add(custom)
        self.db.commit()
        return custom

    def test_migrating_a_custom_card_moves_the_additions(self):
        custom = self.make_custom()
        _status, row = _upsert_collection_item(
            self.db, self.user, CollectionItemCreate(card_id=custom.id, quantity=2))
        self.db.commit()
        self.assertEqual(self.additions()[0].card_id, custom.id)
        match = CustomCardMatch(custom_card_id=custom.id, api_card_id="tst-002", status="pending")
        self.db.add(match)
        self.db.commit()
        parsed = {"id": "tst-002_en", "tcg_card_id": "tst-002", "name": "Tst-002", "set_id": "tst",
                  "number": "002", "lang": "en", "variants_normal": True}
        with patch("api.cards.pokemon_api.get_card", return_value={"id": "tst-002", "name": "Tst-002"}), \
             patch("api.cards.pokemon_api.parse_card_for_db", return_value=parsed), \
             patch("api.cards.apply_cross_language_fallbacks", side_effect=lambda _db, p: p):
            result = migrate_custom_card(match.id, db=self.db, current_user=self.user)
        self.assertEqual(result["status"], "migrated")
        self.assertEqual([(a.card_id, a.quantity) for a in self.additions()], [("tst-002_en", 2)])
        self.assertIsNone(self.db.get(Card, custom.id))

    def test_migrating_into_an_existing_row_moves_the_additions_without_adding_copies(self):
        custom = self.make_custom()
        self.add("tst-002", quantity=1)
        _status, row = _upsert_collection_item(
            self.db, self.user, CollectionItemCreate(card_id=custom.id, quantity=2))
        self.db.commit()
        match = CustomCardMatch(custom_card_id=custom.id, api_card_id="tst-002", status="pending")
        self.db.add(match)
        self.db.commit()
        parsed = {"id": "tst-002_en", "tcg_card_id": "tst-002", "name": "Tst-002", "set_id": "tst",
                  "number": "002", "lang": "en", "variants_normal": True}
        with patch("api.cards.pokemon_api.get_card", return_value={"id": "tst-002", "name": "Tst-002"}), \
             patch("api.cards.pokemon_api.parse_card_for_db", return_value=parsed), \
             patch("api.cards.apply_cross_language_fallbacks", side_effect=lambda _db, p: p):
            migrate_custom_card(match.id, db=self.db, current_user=self.user)
        self.assertEqual(self.total(), 3)
        self.assertEqual({a.card_id for a in self.additions()}, {"tst-002_en"})

    def test_deleting_a_custom_card_still_works(self):
        custom = self.make_custom()
        _status, row = _upsert_collection_item(
            self.db, self.user, CollectionItemCreate(card_id=custom.id, quantity=2))
        self.db.commit()
        delete_custom_card(custom.id, db=self.db, current_user=self.user)
        self.assertEqual(self.additions(), [])
        self.assertIsNone(self.db.get(Card, custom.id))


class TradeTests(AdditionsBase):
    def trade(self, outgoing=None, incoming_qty=2, card="tst-002"):
        return create_trade(
            TradeCreate(
                trade_date=datetime.date(2026, 3, 4),
                outgoing=outgoing or [],
                incoming=[TradeIncomingItemCreate(card_id=f"{card}_en", quantity=incoming_qty)],
            ),
            current_user=self.user, db=self.db,
        )

    def test_cards_received_count_and_cards_sent_never_remove_anything(self):
        mine = self.add("tst-001", quantity=2)
        self.trade([TradeOutgoingItemCreate(collection_item_id=mine.id, quantity=2)])
        self.assertEqual(self.total(card_id="tst-001_en"), 2)  # sold copies still count
        got = self.additions(card_id="tst-002_en")
        self.assertEqual([(a.quantity, a.source) for a in got], [(2, "trade")])
        self.assertIsNotNone(got[0].trade_id)

    def test_editing_a_trade_never_counts_a_card_twice(self):
        response = self.trade(incoming_qty=2)
        item_id = next(i.id for i in response.items if i.direction == "incoming")

        def edit(quantity):
            update_trade(
                response.id,
                TradeUpdate(
                    trade_date=datetime.date(2026, 3, 4),
                    incoming=[TradeIncomingItemUpdate(trade_item_id=item_id, quantity=quantity)],
                ),
                current_user=self.user, db=self.db,
            )

        edit(2)
        self.assertEqual(self.total(card_id="tst-002_en"), 2)
        edit(4)
        self.assertEqual(self.total(card_id="tst-002_en"), 4)
        edit(1)
        self.assertEqual(self.total(card_id="tst-002_en"), 1)

    def test_dropping_an_incoming_card_removes_its_additions(self):
        response = create_trade(
            TradeCreate(
                trade_date=datetime.date(2026, 3, 4),
                incoming=[
                    TradeIncomingItemCreate(card_id="tst-002_en", quantity=2),
                    TradeIncomingItemCreate(card_id="tst-003_en", quantity=1),
                ],
            ),
            current_user=self.user, db=self.db,
        )
        keep = next(i.id for i in response.items if i.card_id == "tst-003_en")
        update_trade(
            response.id,
            TradeUpdate(trade_date=datetime.date(2026, 3, 4),
                        incoming=[TradeIncomingItemUpdate(trade_item_id=keep, quantity=1)]),
            current_user=self.user, db=self.db,
        )
        self.assertEqual(self.total(card_id="tst-002_en"), 0)
        self.assertEqual(self.total(card_id="tst-003_en"), 1)


class ReaderTests(AdditionsBase):
    def test_a_merged_add_counts_in_its_own_week_and_month(self):
        row = self.add(quantity=1)
        self.date_additions(datetime.datetime(2025, 12, 1, 10))  # the original, last year
        self.add(quantity=2)  # merged into last year's row
        merged = self.additions()[-1]
        merged.added_at = datetime.datetime(2026, 3, 3, 10)
        self.db.commit()
        week = recap.weekly_recap(self.db, self.user.id, datetime.datetime(2026, 3, 8, 19, 0))
        self.assertEqual(week["cards_added"], 2)
        data = recap.wrapped(self.db, self.user.id, 2026, today=datetime.date(2026, 12, 20))
        self.assertEqual(data["totals"]["cards"], 2)
        self.assertEqual(data["monthly"][2], 2)
        self.assertEqual(data["best_pull"]["item_id"], row.id)

    def test_a_january_addition_does_not_change_last_years_wrapped(self):
        self.add(quantity=1)
        self.date_additions(datetime.datetime(2025, 6, 1, 10))
        before = recap.wrapped(self.db, self.user.id, 2025, today=datetime.date(2026, 1, 2))
        self.add(quantity=3)  # merged into the 2025 row
        self.additions()[-1].added_at = datetime.datetime(2026, 1, 3, 10)
        self.db.commit()
        after = recap.wrapped(self.db, self.user.id, 2025, today=datetime.date(2026, 1, 4))
        self.assertEqual(before["totals"], after["totals"])
        self.assertEqual(after["totals"]["cards"], 1)

    def test_sold_and_removed_copies_still_count(self):
        row = self.add("big-001", quantity=2)
        self.date_additions(datetime.datetime(2026, 3, 3, 10))
        create_trade(
            TradeCreate(trade_date=datetime.date(2026, 3, 4),
                        outgoing=[TradeOutgoingItemCreate(collection_item_id=row.id, quantity=2)],
                        incoming_cash=5),
            current_user=self.user, db=self.db,
        )
        self.assertIsNone(self.db.get(CollectionItem, row.id))
        week = recap.weekly_recap(self.db, self.user.id, datetime.datetime(2026, 3, 8, 19, 0))
        self.assertEqual(week["cards_added"], 2)
        self.assertEqual(week["best_pull"]["card_id"], "big-001_en")
        self.assertIsNone(week["best_pull"]["item_id"])
        wrapped = recap.wrapped(self.db, self.user.id, 2026, today=datetime.date(2026, 12, 20))
        self.assertEqual(wrapped["totals"]["cards"], 2)
        self.assertIsNone(wrapped["first_card"]["item_id"])

    def test_the_owners_acquired_date_decides_the_period(self):
        row = self.add(quantity=1)
        self.update(row, acquired_at=datetime.datetime(2026, 3, 2, 9))
        self.date_additions(datetime.datetime(2025, 1, 1))
        week = recap.weekly_recap(self.db, self.user.id, datetime.datetime(2026, 3, 8, 19, 0))
        self.assertEqual(week["cards_added"], 1)

    def test_the_quest_ticks_for_a_duplicate(self):
        self.add(quantity=1)
        self.date_additions(datetime.datetime.utcnow() - datetime.timedelta(days=5))
        self.add(quantity=1)  # a duplicate: no new row
        today = datetime.datetime.utcnow().date()
        done = check_quests(self.db, self.user.id, today, ZoneInfo("UTC"), {})
        self.assertIn("add_card", done)
        yesterday = check_quests(self.db, self.user.id, today - datetime.timedelta(days=1), ZoneInfo("UTC"), {})
        self.assertNotIn("add_card", yesterday)


class BigPullTests(AdditionsBase):
    def pulls(self):
        return self.db.query(UserEvent).filter(UserEvent.user_id == self.user.id, UserEvent.kind == "big_pull").all()

    def test_a_duplicate_is_a_big_pull_and_backfilled_rows_are_not(self):
        self.add("big-001", quantity=1)
        self.db.query(CollectionAddition).update({"source": "backfill"})
        self.db.commit()
        evaluate_user(self.db, self.user.id)  # first evaluation: sets the marker only
        evaluate_user(self.db, self.user.id)
        self.assertEqual(self.pulls(), [])
        self.add("big-001", quantity=1)  # merged into the existing row
        evaluate_user(self.db, self.user.id)
        self.assertEqual(len(self.pulls()), 1)
        evaluate_user(self.db, self.user.id)
        self.assertEqual(len(self.pulls()), 1)

    def test_a_backfill_row_newer_than_the_marker_never_creates_an_event(self):
        evaluate_user(self.db, self.user.id)
        self.add("big-001", quantity=1)
        self.db.query(CollectionAddition).update({"source": "backfill"})
        self.db.commit()
        evaluate_user(self.db, self.user.id)
        self.assertEqual(self.pulls(), [])

    def test_tapping_the_quantity_up_and_down_cannot_flood_the_feed(self):
        row = self.add("big-001", quantity=1)
        evaluate_user(self.db, self.user.id)
        for _ in range(3):
            self.update(row, quantity=2)
            evaluate_user(self.db, self.user.id)
            self.update(row, quantity=1)
            evaluate_user(self.db, self.user.id)
        self.assertEqual(len(self.pulls()), 1)

    def test_custom_cards_never_create_events(self):
        custom = Card(id="custom-9", name="Mine", set_id="custom", number="1", lang="en", is_custom=True,
                      custom_owner_id=self.user.id, price_trend=99, price_market=99)
        self.db.add(custom)
        self.db.commit()
        evaluate_user(self.db, self.user.id)
        _upsert_collection_item(self.db, self.user, CollectionItemCreate(card_id="custom-9"))
        self.db.commit()
        evaluate_user(self.db, self.user.id)
        self.assertEqual(self.pulls(), [])


class MigrationTests(AdditionsBase):
    def bare_rows(self):
        """Collection rows made before the record existed: no additions."""
        a = CollectionItem(card_id="tst-001_en", user_id=self.user.id, quantity=3, variant="Normal", lang="en",
                           added_at=datetime.datetime(2026, 3, 3, 8), acquired_at=datetime.datetime(2026, 2, 1))
        b = CollectionItem(card_id="big-001_en", user_id=self.user.id, quantity=1, variant="Holo", lang="en",
                           added_at=datetime.datetime(2025, 7, 1))
        self.db.add_all([a, b])
        self.db.commit()
        return a, b

    def numbers(self):
        week = recap.weekly_recap(self.db, self.user.id, datetime.datetime(2026, 3, 8, 19, 0))
        year = recap.wrapped(self.db, self.user.id, 2026, today=datetime.date(2026, 12, 20))
        return week["cards_added"], year["totals"], year["monthly"]

    def test_backfill_keeps_the_numbers_and_is_safe_to_repeat(self):
        a, b = self.bare_rows()
        self.assertEqual(backfill_collection_additions(self.engine), 2)
        first = self.numbers()
        self.assertEqual(first[1]["cards"], 3)  # tst-001 acquired 1 Feb 2026 (3 copies); the 2025 row is out
        self.assertEqual(backfill_collection_additions(self.engine), 0)
        self.assertEqual(backfill_collection_additions(self.engine), 0)
        self.assertEqual(self.numbers(), first)
        rows = self.additions()
        self.assertEqual([(r.quantity, r.source, r.collection_item_id) for r in rows],
                         [(3, "backfill", a.id), (1, "backfill", b.id)])
        self.assertEqual(rows[0].acquired_at, datetime.datetime(2026, 2, 1))
        self.assertEqual(rows[1].variant, "Holo")

    def test_backfill_dates_a_row_without_added_at_by_acquired_at_and_skips_one_with_neither(self):
        self.db.add_all([
            CollectionItem(card_id="tst-001_en", user_id=self.user.id, quantity=1, variant="Normal", lang="en",
                           added_at=None, acquired_at=datetime.datetime(2024, 5, 6)),
            CollectionItem(card_id="tst-002_en", user_id=self.user.id, quantity=1, variant="Normal", lang="en",
                           added_at=None, acquired_at=None),
        ])
        self.db.commit()
        self.db.execute(text("UPDATE collection SET added_at = NULL"))
        self.db.commit()
        self.assertEqual(backfill_collection_additions(self.engine), 1)
        rows = self.additions()
        self.assertEqual([(r.card_id, r.added_at) for r in rows], [("tst-001_en", datetime.datetime(2024, 5, 6))])

    def test_backfill_leaves_rows_that_already_have_additions_alone(self):
        row = self.add(quantity=2)
        self.update(row, quantity=1)  # the record shrank with a correction
        self.assertEqual(backfill_collection_additions(self.engine), 0)
        self.assertEqual(self.total(), 1)

    def test_backfill_moves_the_big_pull_marker_past_its_rows(self):
        self.bare_rows()
        evaluate_user(self.db, self.user.id)
        backfill_collection_additions(self.engine)
        self.db.expire_all()
        state = self.db.get(ProgressState, self.user.id)
        newest = max(a.id for a in self.additions())
        self.assertEqual(state.last_seen_addition_id, newest)


class WipeAndAccountTests(AdditionsBase):
    def test_the_table_is_classified_for_the_wipe(self):
        self.assertIn("collection_additions", data_wipe.WIPE_TABLES)
        self.assertEqual(data_wipe.unclassified_tables(), set())
        order = [t.name for t in data_wipe.deletion_order()]
        self.assertLess(order.index("collection_additions"), order.index("users"))

    def test_the_only_foreign_keys_point_to_users_collection_and_cards(self):
        targets = {fk.column.table.name for fk in CollectionAddition.__table__.foreign_keys}
        self.assertEqual(targets, {"users", "collection", "cards"})

    def test_the_backup_group_holds_the_table(self):
        from api.backup import BACKUP_GROUPS
        self.assertIn("collection_additions", BACKUP_GROUPS["collection"])

    def test_deleting_an_account_deletes_its_additions(self):
        trainer = User(username="gary", hashed_password="x", role="trainer", is_active=True)
        self.db.add(trainer)
        self.db.commit()
        self.add(quantity=1, user=trainer)
        self.add(quantity=1)
        delete_user(trainer.id, current_user=self.admin, db=self.db)
        self.assertEqual(self.additions(user=trainer), [])
        self.assertEqual(len(self.additions()), 1)


if __name__ == "__main__":
    unittest.main()


ADDITIONS_DUMP = r"""SET statement_timeout = 0;
DROP INDEX IF EXISTS public.ix_collection_additions_user_added;
ALTER TABLE IF EXISTS ONLY public.collection_additions DROP CONSTRAINT IF EXISTS collection_additions_user_id_fkey;
DROP TABLE IF EXISTS public.collection_additions;
CREATE TABLE public.collection_additions (
    id integer NOT NULL,
    user_id integer NOT NULL,
    collection_item_id integer,
    card_id character varying NOT NULL,
    variant character varying NOT NULL,
    lang character varying,
    quantity integer NOT NULL,
    added_at timestamp without time zone NOT NULL,
    acquired_at timestamp without time zone,
    source character varying(20) NOT NULL,
    trade_id integer,
    trade_item_id integer,
    CONSTRAINT ck_collection_additions_quantity CHECK ((quantity >= 1))
);
ALTER TABLE public.collection_additions OWNER TO pokemon;
ALTER TABLE ONLY public.collection_additions
    ADD CONSTRAINT collection_additions_pkey PRIMARY KEY (id);
CREATE INDEX ix_collection_additions_user_added ON public.collection_additions USING btree (user_id, added_at);
ALTER TABLE ONLY public.collection_additions
    ADD CONSTRAINT collection_additions_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;
ALTER TABLE ONLY public.collection_additions
    ADD CONSTRAINT collection_additions_collection_item_id_fkey FOREIGN KEY (collection_item_id) REFERENCES public.collection(id) ON DELETE SET NULL;
"""


@unittest.skipUnless(DEPS_AVAILABLE, "FastAPI/SQLAlchemy are not installed")
class RestoreGuardTests(unittest.TestCase):
    def test_a_dump_that_holds_the_table_is_accepted(self):
        import os
        import tempfile
        from services.restore_sql_guard import check_restore_sql

        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "dump.sql")
            with open(path, "w", newline="\n") as handle:
                handle.write(ADDITIONS_DUMP)
            summary = check_restore_sql(path)
        self.assertIn("collection_additions", summary.created_tables)
        self.assertIn("collection_additions", summary.dropped_tables)
