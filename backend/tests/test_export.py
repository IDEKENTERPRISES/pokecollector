import csv
import io
import unittest

try:
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    import main
    from api.auth import get_current_user
    from database import Base, get_db
    from models import Card, CollectionItem, User

    DEPS = True
except ModuleNotFoundError:
    DEPS = False


@unittest.skipUnless(DEPS, "FastAPI is not installed")
class ExportTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine)
        db = self.Session()
        user = User(username="ash", hashed_password="x", role="trainer", is_active=True)
        db.add(user)
        db.add(Card(id="tst-1_en", tcg_card_id="tst-1", name="Priced", set_id="tst", number="1", lang="en", price_trend=2.0))
        db.add(Card(id="tst-2_en", tcg_card_id="tst-2", name="Unpriced", set_id="tst", number="2", lang="en"))
        db.commit()
        self.user_id = user.id
        db.add(CollectionItem(card_id="tst-1_en", user_id=user.id, quantity=1, condition="NM", variant="Normal", lang="en", purchase_price=0))
        db.add(CollectionItem(card_id="tst-2_en", user_id=user.id, quantity=1, condition="NM", variant="Normal", lang="en", purchase_price=None))
        db.commit()
        db.close()

        def override_db():
            session = self.Session()
            try:
                yield session
            finally:
                session.close()

        def override_user():
            session = self.Session()
            try:
                return session.get(User, self.user_id)
            finally:
                session.close()

        main.app.dependency_overrides[get_db] = override_db
        main.app.dependency_overrides[get_current_user] = override_user
        self.client = TestClient(main.app)

    def tearDown(self):
        main.app.dependency_overrides.pop(get_db, None)
        main.app.dependency_overrides.pop(get_current_user, None)

    def test_infinite_nan_and_huge_rates_are_refused(self):
        for route in ("csv", "pdf"):
            for rate in ("inf", "Infinity", "nan", "1e308", "0", "-1"):
                response = self.client.get(f"/api/export/{route}", params={"exchange_rate": rate, "currency": "USD"})
                self.assertEqual(response.status_code, 422, (route, rate))
        self.assertEqual(self.client.get("/api/export/csv", params={"exchange_rate": "1.08", "currency": "USD"}).status_code, 200)

    def test_zero_price_is_exported_as_zero_and_missing_stays_blank(self):
        response = self.client.get("/api/export/csv")
        self.assertEqual(response.status_code, 200)
        rows = {row["Name"]: row for row in csv.DictReader(io.StringIO(response.content.decode("utf-8-sig")))}
        self.assertEqual(float(rows["Priced"]["Purchase Price (EUR)"]), 0.0)
        self.assertEqual(rows["Priced"]["Current Price (EUR)"], "2.0")
        self.assertEqual(rows["Unpriced"]["Purchase Price (EUR)"], "")
        # No market price is stored as 0 by the price helper, so it is exported as 0, not blank.
        self.assertEqual(float(rows["Unpriced"]["Current Price (EUR)"]), 0.0)


if __name__ == "__main__":
    unittest.main()
