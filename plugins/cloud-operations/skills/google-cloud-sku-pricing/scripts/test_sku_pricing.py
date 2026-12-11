"""Offline regression tests for the SQLite pricing calculator."""

from contextlib import closing
from decimal import Decimal
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

import parquet_pricing
import sku_pricing as pricing


class SQLitePricingTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "prices #1.sqlite"
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
                CREATE TABLE metadata(key, value);
                CREATE TABLE services(service_id, display_name);
                CREATE TABLE skus(sku_id, service_id);
                CREATE TABLE sku_regions(sku_id, region);
                CREATE TABLE product_categories(sku_id, category);
                CREATE TABLE price_models(
                    sku_id, consumption_model_id, consumption_model_description,
                    currency_code, unit, unit_description, unit_quantity,
                    aggregation_level, aggregation_interval
                );
                CREATE TABLE price_tiers(sku_id, consumption_model_id, start_amount, list_price);
                INSERT INTO price_models VALUES
                    ('A', 'D', 'Default', 'USD', 'h', 'hour', '3', '', ''),
                    ('B', 'D', 'Default', 'USD', 'h', 'hour', '3.00', '', '');
                INSERT INTO price_tiers VALUES
                    ('A', 'D', '10', '1.50'), ('A', 'D', '0', '3'),
                    ('B', 'D', '0', 0.1);
                CREATE VIEW pricing AS
                    SELECT m.*, CAST(t.start_amount AS NUMERIC) AS tier_start,
                           t.rowid AS tier_position, t.list_price,
                           'test' AS snapshot_id, 'v2beta' AS api_version,
                           '2026-01-01' AS retrieved_at, 1 AS pagination_complete
                    FROM price_models m
                    JOIN price_tiers t USING (sku_id, consumption_model_id);
            """)

    def update(self, sql: str) -> None:
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript(sql)

    def test_tiers_and_decimal_unit_conversion_with_a_read_only_snapshot(self) -> None:
        with closing(pricing.connect(self.path)) as db:
            with self.assertRaisesRegex(sqlite3.OperationalError, "readonly"):
                db.execute("DELETE FROM price_models")
            self.assertEqual(pricing.rate(db, "A", None, Decimal(10))["price_per_base_unit"], "0.5")
            self.assertEqual(pricing.progressive_cost(db, "A", None, Decimal(1))["total_cost"], "1")
            self.assertEqual(pricing.progressive_cost(db, "A", None, Decimal(12))["total_cost"], "11")
            self.assertEqual(pricing.progressive_cost(db, "A", None, Decimal(0))["components"], [])
            result = pricing.compare(db, ["A", "B"], None, Decimal(12))
            self.assertEqual(result["cheapest_sku_id"], "B")
            self.assertEqual(result["difference_per_base_unit"], "0.4" + "6" * 48 + "7")
            with self.assertRaisesRegex(ValueError, "distinct"):
                pricing.compare(db, ["A", "A"], None, Decimal(0))

    def test_bad_usage_and_zero_unit_return_json_errors(self) -> None:
        self.update("UPDATE price_models SET unit_quantity = '0';")
        for usage, expected in (("NaN", "finite"), ("Infinity", "finite"), ("0", "positive")):
            with self.subTest(usage=usage):
                result = subprocess.run(
                    [sys.executable, pricing.__file__, "--db", str(self.path),
                     "rate", "--sku-id", "A", "--usage", usage],
                    cwd=self.path.parent, capture_output=True, text=True, timeout=30, check=False,
                )
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn(expected, json.loads(result.stderr)["error"])
                self.assertEqual(result.stdout, "")

    def test_partial_and_duplicate_tiers_cannot_understate_cost(self) -> None:
        self.update("DELETE FROM price_tiers WHERE sku_id='A' AND start_amount='0';")
        with closing(pricing.connect(self.path)) as db:
            with self.assertRaisesRegex(ValueError, "tier at zero"):
                pricing.progressive_cost(db, "A", None, Decimal(12))
            self.assertEqual(pricing.rate(db, "A", None, Decimal(12))["tier_start"], "10")
        self.update("INSERT INTO price_tiers VALUES ('A', 'D', '10.0', '2.50');")
        with closing(pricing.connect(self.path)) as db:
            with self.assertRaisesRegex(ValueError, "unique"):
                pricing.rate(db, "A", None, Decimal(12))

    def test_ambiguous_default_requires_explicit_model(self) -> None:
        self.update("""
            INSERT INTO price_models VALUES ('A', 'E', 'Default', 'USD', 'h', 'hour', '3', '', '');
            INSERT INTO price_tiers VALUES ('A', 'E', '0', '1');
        """)
        for descriptions in ("duplicate", "none", "unique"):
            if descriptions == "none":
                self.update("UPDATE price_models SET consumption_model_description = consumption_model_id;")
            if descriptions == "unique":
                self.update("UPDATE price_models SET consumption_model_description = 'Default' WHERE consumption_model_id = 'E';")
            with closing(pricing.connect(self.path)) as db:
                for helper in (pricing, parquet_pricing):
                    with self.subTest(descriptions=descriptions, helper=helper.__name__):
                        if descriptions == "unique":
                            self.assertEqual(helper.resolve_model(db, "A", None)["consumption_model_id"], "E")
                        else:
                            with self.assertRaisesRegex(ValueError, "--model"):
                                helper.rate(db, "A", None, Decimal(1))
                        self.assertEqual(helper.rate(db, "A", "D", Decimal(1))["price_per_base_unit"], "1")

    def test_query_helpers_agree_on_a_shared_relational_fixture(self) -> None:
        # The view exercises both SQL projections and both calculators. The
        # Parquet integration suite separately covers DuckDB file loading.
        with closing(pricing.connect(self.path)) as db:
            for method, subject in (("rate", "A"), ("progressive_cost", "A"), ("compare", ["A", "B"])):
                for amount in ("0", "1", "10", "12.5"):
                    with self.subTest(method=method, amount=amount):
                        actual = getattr(parquet_pricing, method)(db, subject, None, Decimal(amount))
                        expected = getattr(pricing, method)(db, subject, None, Decimal(amount))
                        del actual["snapshot"], expected["snapshot"]
                        self.assertEqual(actual, expected)
            for helper in (pricing, parquet_pricing):
                with self.assertRaisesRegex(ValueError, "finite"):
                    helper.rate(db, "A", None, Decimal("NaN"))
                with self.assertRaisesRegex(ValueError, "distinct"):
                    helper.compare(db, ["A", "A"], None, Decimal(0))
        for sql, expected in (
            ("DELETE FROM price_tiers WHERE sku_id='A' AND start_amount='0';", "tier at zero"),
            ("INSERT INTO price_tiers VALUES ('A', 'D', '10.0', '2.50');", "unique"),
            ("UPDATE price_models SET unit_quantity='0' WHERE sku_id='B';", "positive"),
        ):
            self.update(sql)
            with closing(pricing.connect(self.path)) as db:
                for helper in (pricing, parquet_pricing):
                    with self.subTest(expected=expected, helper=helper.__name__):
                        with self.assertRaisesRegex(ValueError, expected):
                            helper.progressive_cost(db, "B" if expected == "positive" else "A", None, Decimal(12))

    def test_parquet_snapshot_checks_all_rows(self) -> None:
        with closing(sqlite3.connect(":memory:")) as db:
            # DuckDB returns bool for a BOOLEAN column, SQLite returns int.
            db.row_factory = lambda cursor, row: (bool(row[0]), *row[1:])
            db.execute("CREATE TABLE pricing(pagination_complete, snapshot_id, retrieved_at, api_version, currency_code)")
            with self.assertRaisesRegex(ValueError, "no rows"):
                parquet_pricing.validate_snapshot(db)
            db.execute("INSERT INTO pricing VALUES (1, 'test', '2026-01-01', 'v2beta', 'USD')")
            db.execute("INSERT INTO pricing SELECT * FROM pricing")
            parquet_pricing.validate_snapshot(db)
            db.execute("UPDATE pricing SET currency_code = 'EUR' WHERE rowid = 2")
            with self.assertRaisesRegex(ValueError, "mixed"):
                parquet_pricing.validate_snapshot(db)
            db.execute("UPDATE pricing SET pagination_complete = 0 WHERE rowid = 2")
            with self.assertRaisesRegex(ValueError, "pagination"):
                parquet_pricing.validate_snapshot(db)


if __name__ == "__main__":
    unittest.main()
