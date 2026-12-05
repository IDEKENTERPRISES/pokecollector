import csv
import datetime
import io
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from services.csv_safety import escape_csv_cell, escape_csv_row, unescape_csv_cell

try:
    from api import export

    DEPS_AVAILABLE = True
except ModuleNotFoundError:
    DEPS_AVAILABLE = False


class CsvCellTests(unittest.TestCase):
    def test_formula_text_is_prefixed(self):
        for value in ("=1+1", "+1", "-1+2", "@SUM(A1)", "\tx", "\rx"):
            self.assertEqual(escape_csv_cell(value), f"'{value}", repr(value))

    def test_other_values_are_untouched(self):
        for value in ("Pikachu", "", "'quoted", "a=b", "4/102", -5, -2.5, 0, None):
            self.assertEqual(escape_csv_cell(value), value, repr(value))

    def test_rows(self):
        self.assertEqual(escape_csv_row(["=a", -1.5]), ["'=a", -1.5])
        self.assertEqual(escape_csv_row({"name": "@a", "price": -1}), {"name": "'@a", "price": -1})

    def test_unescape_restores_only_escaped_values(self):
        for value in ("=a", "-a", "'quoted", "plain", "'=literal"[1:], None):
            self.assertEqual(unescape_csv_cell(escape_csv_cell(value)), value, repr(value))
        self.assertEqual(unescape_csv_cell("'quoted"), "'quoted")


@unittest.skipUnless(DEPS_AVAILABLE, "backend dependencies are not installed")
class CollectionExportTests(unittest.IsolatedAsyncioTestCase):
    async def test_text_cells_are_escaped_and_negative_numbers_kept(self):
        card = SimpleNamespace(
            id="custom-1", name='=HYPERLINK("x")', number="+1", rarity="@r",
            set_ref=SimpleNamespace(name="-set"),
        )
        item = SimpleNamespace(
            card=card, variant="Normal", condition="NM", lang="en", quantity=1,
            purchase_price=-2.5, printing_detail_tags=[], added_at=datetime.datetime(2026, 1, 2),
        )
        db = MagicMock()
        db.query.return_value.join.return_value.options.return_value.filter.return_value.all.return_value = [item]
        with patch.object(export, "visible_any_card_filter", return_value=True), \
                patch.object(export, "effective_market_price", return_value=3.0), \
                patch.object(export, "joinedload", MagicMock()):
            response = export.export_csv(
                price_field="price_trend", currency="EUR", exchange_rate=1.0,
                db=db, current_user=SimpleNamespace(id=1),
            )
            body = b"".join([chunk async for chunk in response.body_iterator])

        row = list(csv.reader(io.StringIO(body.decode("utf-8-sig"))))[1]
        self.assertEqual(row[1:5], ['\'=HYPERLINK("x")', "'-set", "'+1", "'@r"])
        self.assertEqual(row[10], "-2.5")


if __name__ == "__main__":
    unittest.main()
