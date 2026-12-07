import datetime
import unittest

try:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    import api.products as products_api
    from api.auth import get_current_user
    from database import Base, get_db
    from models import Card, CollectionItem, ProductCard, ProductLedgerEntry, ProductPurchase, User
    from schemas import ProductPurchaseCreate, ProductPurchaseUpdate

    DEPS_AVAILABLE = True
except ModuleNotFoundError:
    DEPS_AVAILABLE = False

KEY = "44444444-4444-4444-8444-444444444444"


@unittest.skipUnless(DEPS_AVAILABLE, "FastAPI/SQLAlchemy are not installed")
class ProductRouteTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()
        self.user = User(username="ash", hashed_password="x", role="trainer", is_active=True)
        self.card = Card(
            id="sv1-1_en", tcg_card_id="sv1-1", name="Sprigatito", set_id="sv1", number="1", lang="en",
            price_trend=10, price_market=9, variants_normal=True,
        )
        self.db.add_all([self.user, self.card])
        self.db.commit()
        app = FastAPI()
        app.include_router(products_api.router, prefix="/api/products")

        def override_db():
            yield self.db

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[get_current_user] = lambda: self.user
        self.client = TestClient(app)

    def tearDown(self):
        self.client.close()
        self.db.close()
        self.engine.dispose()

    def body(self, **extra):
        body = {"product_name": "Collection Box", "product_type": "Tin", "purchase_price": 30,
                "purchase_date": "2026-05-30"}
        body.update(extra)
        return body

    def add_product(self):
        product = ProductPurchase(
            product_name="Box", product_type="Tin", purchase_price=50, user_id=self.user.id,
            purchase_date=datetime.date(2026, 5, 30),
        )
        self.db.add(product)
        self.db.commit()
        return product

    # --- validation --------------------------------------------------------

    def test_update_refuses_explicit_nulls_for_required_fields(self):
        product = self.add_product()
        for field in ("product_name", "purchase_date", "product_type", "purchase_price"):
            response = self.client.put(f"/api/products/{product.id}", json={field: None})
            self.assertEqual(response.status_code, 422, field)
        self.db.refresh(product)
        self.assertEqual((product.product_name, product.product_type), ("Box", "Tin"))

    def test_text_and_list_limits(self):
        product = self.add_product()
        for payload in (self.body(product_name="x" * 256), self.body(notes="x" * 2001)):
            self.assertEqual(self.client.post("/api/products/", json=payload).status_code, 422)
            self.assertEqual(self.client.post("/api/products/batch", json=payload).status_code, 422)
        self.assertEqual(self.client.put(f"/api/products/{product.id}", json={"notes": "x" * 2001}).status_code, 422)
        self.assertEqual(self.client.put(
            "/api/products/lifecycle/bulk",
            json={"product_ids": list(range(1, 502)), "lifecycle_status": "opened"}).status_code, 422)
        ok = self.client.post("/api/products/", json=self.body(product_name="x" * 255, notes="y" * 2000))
        self.assertEqual(ok.status_code, 200, ok.text)

    def test_product_type_is_normalised_and_unknown_types_become_other(self):
        self.assertEqual(ProductPurchaseCreate(**self.body(product_type="tin")).product_type, "Tin")
        self.assertEqual(ProductPurchaseCreate(**self.body(product_type=" ETB ")).product_type, "Other")
        self.assertIsNone(ProductPurchaseCreate(**self.body(product_type=None)).product_type)
        self.assertEqual(ProductPurchaseUpdate(product_type="Mystery").product_type, "Other")
        created = self.client.post("/api/products/", json=self.body(product_type="Mystery"))
        self.assertEqual(created.json()["product_type"], "Other")

    def test_stored_unknown_types_still_load(self):
        product = self.add_product()
        product.product_type = "Legacy Thing"
        self.db.commit()
        response = self.client.get("/api/products/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()[0]["product_type"], "Legacy Thing")

    # --- retry safety ------------------------------------------------------

    def count(self, model=ProductPurchase):
        return self.db.query(model).count()

    def test_the_same_key_creates_one_product(self):
        headers = {"Idempotency-Key": KEY}
        first = self.client.post("/api/products/", json=self.body(), headers=headers)
        second = self.client.post("/api/products/", json=self.body(), headers=headers)
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(second.json(), first.json())
        self.assertEqual(second.headers["Idempotent-Replayed"], "true")
        self.assertEqual(self.count(), 1)
        different = self.client.post("/api/products/", json=self.body(purchase_price=31), headers=headers)
        self.assertGreaterEqual(different.status_code, 400)
        self.assertEqual(self.count(), 1)

    def test_the_same_key_creates_one_batch(self):
        headers = {"Idempotency-Key": KEY}
        payload = self.body(quantity=3)
        first = self.client.post("/api/products/batch", json=payload, headers=headers)
        second = self.client.post("/api/products/batch", json=payload, headers=headers)
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(len(first.json()), 3)
        self.assertEqual(second.json(), first.json())
        self.assertEqual(self.count(), 3)
        self.assertEqual(self.client.post("/api/products/batch", json=payload).status_code, 200)
        self.assertEqual(self.count(), 6)

    def test_the_same_key_sells_once(self):
        product = self.add_product()
        item = CollectionItem(
            card_id=self.card.id, user_id=self.user.id, quantity=3, condition="NM", variant="Normal", lang="en",
            purchase_price=2, added_at=datetime.datetime.utcnow(),
        )
        self.db.add(item)
        self.db.commit()
        link = self.client.post(
            f"/api/products/{product.id}/cards", json={"collection_item_id": item.id, "quantity": 3})
        self.assertEqual(link.status_code, 200, link.text)
        product_card = self.db.query(ProductCard).one()
        url = f"/api/products/{product.id}/cards/{product_card.id}/sell"
        sale = {"quantity": 1, "sold_price": 4, "sold_date": "2026-06-01"}
        headers = {"Idempotency-Key": KEY}
        first = self.client.post(url, json=sale, headers=headers)
        second = self.client.post(url, json=sale, headers=headers)
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(second.json(), first.json())
        self.assertEqual(self.count(ProductLedgerEntry), 1)
        self.db.refresh(item)
        self.assertEqual(item.quantity, 2)
        # Without a key a second request is a second sale.
        self.assertEqual(self.client.post(url, json=sale).status_code, 200)
        self.assertEqual(self.count(ProductLedgerEntry), 2)

    def test_a_failed_keyed_sale_stores_nothing(self):
        product = self.add_product()
        url = f"/api/products/{product.id}/cards/999/sell"
        sale = {"quantity": 1, "sold_price": 4, "sold_date": "2026-06-01"}
        self.assertEqual(self.client.post(url, json=sale, headers={"Idempotency-Key": KEY}).status_code, 404)
        self.assertEqual(self.count(ProductLedgerEntry), 0)


if __name__ == "__main__":
    unittest.main()
