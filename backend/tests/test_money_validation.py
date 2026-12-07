import datetime
import json
import unittest

try:
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    import main
    from api.auth import get_current_user
    from database import Base, get_db
    from models import (
        Card, CollectionItem, ProductPurchase, ScanJob, ScanJobItem, Trade, User, WishlistItem,
    )
    from services.money import MAX_MONEY, is_valid_money, log_money_cleanup, money_cleanup_statements, stored_money

    DEPS_AVAILABLE = True
except ModuleNotFoundError:
    DEPS_AVAILABLE = False

# Raw JSON tokens: Python's parser (and so the API) accepts the first three.
BAD_JSON_AMOUNTS = ("NaN", "Infinity", "-Infinity", "-1", "1e300", "1e999")
CSV_HEADER = "set_code,number,quantity,condition,variant,lang,purchase_price,printing_details\n"


@unittest.skipUnless(DEPS_AVAILABLE, "API dependencies are not installed")
class MoneyHelperTests(unittest.TestCase):
    def test_bounds(self):
        for value in (0, 12.5, MAX_MONEY):
            self.assertTrue(is_valid_money(value), value)
        for value in (None, True, -0.01, MAX_MONEY + 1, float("nan"), float("inf"), float("-inf"), "x"):
            self.assertFalse(is_valid_money(value), value)
        self.assertEqual(stored_money(float("nan")), 0.0)
        self.assertEqual(stored_money(3), 3.0)


@unittest.skipUnless(DEPS_AVAILABLE, "API dependencies are not installed")
class MoneyCleanupLogTests(unittest.TestCase):
    def test_changed_rows_are_logged_as_a_warning(self):
        statement = money_cleanup_statements()[0]
        with self.assertLogs("services.money", level="WARNING") as logs:
            log_money_cleanup(statement, 3)
        self.assertIn("3 row(s)", logs.output[0])
        self.assertIn("UPDATE collection", logs.output[0])

    def test_nothing_is_logged_when_no_row_changed(self):
        with self.assertNoLogs("services.money", level="WARNING"):
            log_money_cleanup("UPDATE collection SET purchase_price = NULL", 0)
            log_money_cleanup("UPDATE collection SET purchase_price = NULL", None)


@unittest.skipUnless(DEPS_AVAILABLE, "FastAPI is not installed")
class MoneyApiTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine, autoflush=False)
        self.db = self.Session()
        self.user = User(username="money-a", hashed_password="x", is_active=True)
        self.other = User(username="money-b", hashed_password="x", is_active=True)
        self.card = Card(
            id="tst-1_en", tcg_card_id="tst-1", name="Test", set_id="tst", number="1",
            lang="en", variants_normal=True, price_trend=2.0,
        )
        self.db.add_all([self.user, self.other, self.card])
        self.db.commit()
        self.user_id, self.other_id = self.user.id, self.other.id

        def override_db():
            session = self.Session()
            try:
                yield session
            finally:
                session.close()

        main.app.dependency_overrides[get_db] = override_db
        main.app.dependency_overrides[get_current_user] = lambda: self.user
        self.addCleanup(main.app.dependency_overrides.clear)
        self.client = TestClient(main.app)

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def send(self, method, url, payload, amount):
        """Send ``payload`` with every "$" replaced by a raw JSON number token."""
        body = json.dumps(payload).replace('"$"', amount)
        return self.client.request(method, url, content=body, headers={"Content-Type": "application/json"})

    def assert_refused(self, method, url, payload):
        for amount in BAD_JSON_AMOUNTS:
            with self.subTest(url=url, amount=amount):
                response = self.send(method, url, payload, amount)
                self.assertEqual(response.status_code, 422, response.text)

    def count(self, model):
        self.db.expire_all()
        return self.db.query(model).count()

    def own(self, user_id, **fields):
        item = CollectionItem(user_id=user_id, card_id=self.card.id, lang="en", condition="NM",
                              variant="Normal", **{"quantity": 1, **fields})
        self.db.add(item)
        self.db.commit()
        return item

    def test_collection_add_bulk_add_and_update_refuse_bad_prices(self):
        add = {"card_id": "tst-1_en", "purchase_price": "$"}
        self.assert_refused("POST", "/api/collection/", add)
        self.assert_refused("POST", "/api/collection/bulk-add", {"items": [add]})
        self.assertEqual(self.count(CollectionItem), 0)

        item = self.own(self.user_id, purchase_price=1.5)
        self.assert_refused("PUT", f"/api/collection/{item.id}", {"purchase_price": "$"})
        self.db.refresh(item)
        self.assertEqual(item.purchase_price, 1.5)

    def test_valid_prices_are_still_accepted(self):
        for price in ("0", "12.5", "null", str(int(MAX_MONEY))):
            response = self.send("POST", "/api/collection/", {"card_id": "tst-1_en", "purchase_price": "$"}, price)
            self.assertEqual(response.status_code, 200, response.text)

    def test_repeated_adds_group_into_one_row(self):
        for _ in range(3):
            response = self.client.post("/api/collection/", json={
                "card_id": "tst-1_en", "quantity": 2, "printing_details": ["Stamp"],
            })
            self.assertEqual(response.status_code, 200, response.text)
        response = self.client.post("/api/collection/bulk-add", json={
            "items": [{"card_id": "tst-1_en"}, {"card_id": "tst-1_en"}],
        })
        self.assertEqual((response.json()["added"], response.json()["updated"]), (1, 1))
        self.db.expire_all()
        self.assertEqual(sorted(row.quantity for row in self.db.query(CollectionItem)), [2, 6])

    def test_resolve_and_add_refuses_bad_prices(self):
        job = ScanJob(user_id=self.user_id, expires_at=datetime.datetime(2100, 1, 1))
        self.db.add(job)
        self.db.flush()
        item = ScanJobItem(job_id=job.id, user_id=self.user_id, position=0, status="done", byte_size=1, matches=[{"tcg_card_id": "tst-1"}])
        self.db.add(item)
        self.db.commit()
        self.assert_refused(
            "POST", f"/api/cards/recognize/jobs/{job.id}/items/{item.id}/resolve-and-add",
            {"card_id": "tst-1_en", "confirmed_card_id": "tst-1", "purchase_price": "$"},
        )
        self.assertEqual(self.count(CollectionItem), 0)

    def test_csv_import_refuses_bad_prices(self):
        for amount in ("nan", "inf", "-1", "1e300"):
            with self.subTest(amount=amount):
                response = self.client.post("/api/collection/import-csv", files={
                    "file": ("c.csv", f"{CSV_HEADER}TST,1,1,NM,Normal,en,{amount},\n", "text/csv"),
                })
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()["failed"], 1)
                self.assertIn("purchase_price", response.json()["errors"][0])
        self.assertEqual(self.count(CollectionItem), 0)

    def test_wishlist_alerts_refuse_bad_amounts(self):
        for field in ("price_alert_above", "price_alert_below"):
            self.assert_refused("POST", "/api/wishlist/", {"card_id": "tst-1_en", field: "$"})
        self.assertEqual(self.count(WishlistItem), 0)

    def test_products_and_trades_refuse_bad_amounts(self):
        product = {"product_name": "Box", "purchase_date": "2026-01-01", "purchase_price": 1}
        for field in ("purchase_price", "current_value", "sold_price"):
            self.assert_refused("POST", "/api/products/", {**product, field: "$"})
        self.assertEqual(self.count(ProductPurchase), 0)

        incoming = {"card_id": "tst-1_en"}
        for trade in (
            {"incoming": [{**incoming, "purchase_price": "$"}]},
            {"incoming": [{**incoming, "value_per_card": "$"}]},
            {"incoming": [incoming], "outgoing_cash": "$"},
        ):
            self.assert_refused("POST", "/api/trades/", {"trade_date": "2026-01-01", **trade})
        self.assertEqual(self.count(Trade), 0)

    def test_stored_bad_amounts_do_not_break_leaderboard_or_compare(self):
        for price in (float("inf"), float("-inf"), -5.0, 1e308):
            self.own(self.other_id, quantity=3, purchase_price=price)
        self.own(self.other_id, purchase_price=4.0)
        for field in ("purchase_price", "current_value", "sold_price"):
            values = {"purchase_price": 1.0, field: float("inf")}
            self.db.add(ProductPurchase(
                user_id=self.other_id, product_name=field, purchase_date=datetime.date(2026, 1, 1), **values,
            ))
        self.db.commit()

        leaderboard = self.client.get("/api/social/leaderboard")
        self.assertEqual(leaderboard.status_code, 200, leaderboard.text)
        entry = next(row for row in leaderboard.json() if row["user_id"] == self.other_id)
        # The one valid card price plus the two valid product costs still held.
        self.assertLess(entry["total_invested"], 10)

        compare = self.client.get(f"/api/social/compare/{self.other_id}")
        self.assertEqual(compare.status_code, 200, compare.text)


if __name__ == "__main__":
    unittest.main()
