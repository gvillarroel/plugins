#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["duckdb==1.4.4", "pyarrow==25.0.1", "pytz==2025.2"]
# ///
"""Regression tests for the pricing Parquet exporter and query helper."""

from __future__ import annotations

from decimal import Decimal
from io import BytesIO
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import pyarrow.parquet as pq


SCRIPT_DIR = Path(__file__).resolve().parent


def import_path(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


EXPORTER = import_path("pricing_parquet_exporter", SCRIPT_DIR / "export_pricing_parquet.py")


def write_jsonl(path: Path, rows: list[dict[str, object]]) -> None:
    path.write_text(
        "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows),
        encoding="utf-8",
    )


class PricingParquetTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.raw = self.root / "raw"
        self.raw.mkdir()
        services = [
            {
                "name": "services/SERVICE-1",
                "serviceId": "SERVICE-1",
                "displayName": "Test Compute",
            }
        ]
        skus = [
            {
                "name": "skus/SKU-A",
                "skuId": "SKU-A",
                "displayName": "Regional core A",
                "service": "services/SERVICE-1",
                "geoTaxonomy": {
                    "type": "TYPE_REGIONAL",
                    "regionalMetadata": {"region": {"region": "us-central1"}},
                },
                "productTaxonomy": {
                    "taxonomyCategories": [
                        {"category": "GCP"},
                        {"category": "Test Cores"},
                    ]
                },
            },
            {
                "name": "skus/SKU-B",
                "skuId": "SKU-B",
                "displayName": "Regional core B",
                "service": "services/SERVICE-1",
                "geoTaxonomy": {
                    "type": "TYPE_REGIONAL",
                    "regionalMetadata": {"region": {"region": "us-east1"}},
                },
                "productTaxonomy": {
                    "taxonomyCategories": [
                        {"category": "GCP"},
                        {"category": "Test Cores"},
                    ]
                },
            },
        ]

        def price(sku_id: str, first_nanos: int, second_nanos: int) -> dict[str, object]:
            return {
                "name": f"skus/{sku_id}/price",
                "currencyCode": "USD",
                "skuPrices": [
                    {
                        "consumptionModel": "consumptionModels/DEFAULT-1",
                        "consumptionModelDescription": "Default",
                        "valueType": "rate",
                        "rate": {
                            "aggregationInfo": {
                                "level": "LEVEL_ACCOUNT",
                                "interval": "INTERVAL_MONTHLY",
                            },
                            "unitInfo": {
                                "unit": "h",
                                "unitDescription": "hour",
                                "unitQuantity": {"value": "100"},
                            },
                            "tiers": [
                                {
                                    "startAmount": {"value": "0"},
                                    "listPrice": {
                                        "currencyCode": "USD",
                                        "nanos": first_nanos,
                                    },
                                },
                                {
                                    "startAmount": {"value": "1000"},
                                    "listPrice": {
                                        "currencyCode": "USD",
                                        "nanos": second_nanos,
                                    },
                                },
                            ],
                        },
                    }
                ],
            }

        prices = [price("SKU-A", 400_000_000, 300_000_000), price("SKU-B", 500_000_000, 250_000_000)]
        paths_and_rows = [
            (self.raw / "services.jsonl", "services", services),
            (self.raw / "skus.jsonl", "skus", skus),
            (self.raw / "prices-usd.jsonl", "prices", prices),
        ]
        sources = []
        for path, collection, rows in paths_and_rows:
            write_jsonl(path, rows)
            sources.append(
                {
                    "collection": collection,
                    "endpoint": f"https://example.invalid/{collection}",
                    "file": path.name,
                    "pages": 1,
                    "rows": len(rows),
                    "sha256": EXPORTER.sha256_file(path),
                }
            )
        EXPORTER.write_json(
            self.raw / "manifest.json",
            {
                "schemaVersion": 1,
                "apiVersion": "v2beta",
                "currencyCode": "USD",
                "paginationComplete": True,
                "retrievalStartedAt": "2026-08-26T00:00:00+00:00",
                "retrievalCompletedAt": "2026-08-26T00:01:00+00:00",
                "snapshotId": "gcp-pricing-test",
                "sources": sources,
            },
        )
        self.parquet = self.root / "pricing.parquet"
        self.manifest = self.root / "pricing.manifest.json"

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def export(self) -> dict[str, object]:
        return EXPORTER.export_parquet(
            self.raw,
            self.parquet,
            self.manifest,
            "USD",
            EXPORTER.pa.Codec.maximum_compression_level("zstd"),
            2,
            2,
            False,
        )

    def test_export_is_exact_complete_and_zstd_compressed(self) -> None:
        result = self.export()
        self.assertEqual(result["normalization"]["price_tiers"], 4)
        self.assertEqual(result["parquet"]["compression"], "ZSTD")
        self.assertEqual(
            result["parquet"]["compressionLevel"],
            EXPORTER.pa.Codec.maximum_compression_level("zstd"),
        )
        parquet = pq.ParquetFile(self.parquet)
        self.assertEqual(parquet.metadata.num_rows, 4)
        for row_group in range(parquet.metadata.num_row_groups):
            for column in range(parquet.metadata.num_columns):
                self.assertEqual(
                    parquet.metadata.row_group(row_group).column(column).compression,
                    "ZSTD",
                )
        table = pq.read_table(self.parquet, columns=["unit_quantity", "tier_start", "list_price"])
        self.assertEqual(str(table.schema.field("list_price").type), "decimal128(38, 9)")
        self.assertEqual(table.column("list_price").to_pylist()[0], Decimal("0.400000000"))

    def test_query_helper_preserves_tiers_costs_filters_and_comparison(self) -> None:
        QUERY = import_path("pricing_parquet_query", SCRIPT_DIR / "parquet_pricing.py")
        self.export()
        connection = QUERY.connect(self.parquet)
        try:
            rate = QUERY.rate(connection, "SKU-A", "Default", Decimal("1500"))
            self.assertEqual(rate["tier_start"], "1000")
            self.assertEqual(rate["price_per_base_unit"], "0.003")
            cost = QUERY.progressive_cost(connection, "SKU-A", "Default", Decimal("1500"))
            self.assertEqual(cost["total_cost"], "5.5")
            count = QUERY.count_skus(connection, "SERVICE-1", "us-central1", "Test Cores")
            self.assertEqual(count["count"], 1)
            comparison = QUERY.compare(
                connection, ["SKU-A", "SKU-B"], "Default", Decimal("1500")
            )
            self.assertEqual(comparison["cheapest_sku_id"], "SKU-B")
            self.assertEqual(comparison["difference_per_base_unit"], "0.0005")
            self.assertEqual(
                comparison["snapshot"]["retrieved_at"], "2026-08-26T00:01:00+00:00"
            )
        finally:
            connection.close()

    def test_source_hash_mismatch_fails_closed(self) -> None:
        manifest_path = self.raw / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["sources"][0]["sha256"] = "0" * 64
        EXPORTER.write_json(manifest_path, manifest)
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            self.export()

    def test_hashes_must_cover_the_actual_files_and_only_once(self) -> None:
        path = self.raw / "manifest.json"
        original = path.read_bytes()
        for case in ("misdirected", "duplicate"):
            with self.subTest(case=case):
                manifest = json.loads(original)
                source = manifest["sources"][0]
                if case == "misdirected":
                    source["file"] = manifest["sources"][1]["file"]
                    source["sha256"] = manifest["sources"][1]["sha256"]
                else:
                    manifest["sources"].append(source)
                EXPORTER.write_json(path, manifest)
                with self.assertRaisesRegex(ValueError, "Unexpected raw file|Duplicate raw collection"):
                    self.export()
                self.assertFalse(self.parquet.exists())

    def test_decimal_preserves_full_precision_and_rejects_silent_rounding(self) -> None:
        largest = "99999999999999999999999999999.999999999"
        self.assertEqual(EXPORTER.exact_decimal(largest, "tier"), Decimal(largest))
        self.assertEqual(
            EXPORTER.money_decimal({"units": largest.split(".")[0], "nanos": 999999999}),
            Decimal(largest),
        )
        self.assertEqual(EXPORTER.exact_decimal("1.1000000000", "tier"), Decimal("1.1"))
        for value in ("1e29", "1e-10", largest + "1"):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "does not fit"):
                EXPORTER.exact_decimal(value, "tier")
        for money in ({"units": "1.01"}, {"nanos": -1000000000}, {"units": 1, "nanos": -1}):
            with self.subTest(money=money), self.assertRaisesRegex(ValueError, "Money"):
                EXPORTER.money_decimal(money)

    def test_invalid_tiers_cannot_publish_a_partial_catalog(self) -> None:
        path = self.raw / "prices-usd.jsonl"
        original = path.read_bytes().splitlines()
        manifest_path = self.raw / "manifest.json"
        manifest = json.loads(manifest_path.read_bytes())
        for case, expected in (
            ("currency", "Currency mismatch"),
            ("missing", "Incomplete tier"),
            ("duplicate", "non-negative and unique"),
            ("quantity", "Nonpositive unit quantity"),
        ):
            with self.subTest(case=case):
                prices = [json.loads(line) for line in original]
                rate = prices[-1]["skuPrices"][0]["rate"]
                tier = rate["tiers"][-1]
                if case == "currency":
                    tier["listPrice"]["currencyCode"] = "EUR"
                if case == "missing":
                    del tier["listPrice"]
                if case == "duplicate":
                    tier["startAmount"]["value"] = "0.000"
                if case == "quantity":
                    rate["unitInfo"]["unitQuantity"]["value"] = "-1"
                write_jsonl(path, prices)
                manifest["sources"][-1]["sha256"] = EXPORTER.sha256_file(path)
                EXPORTER.write_json(manifest_path, manifest)
                with self.assertRaisesRegex(ValueError, expected):
                    self.export()
                self.assertFalse(self.parquet.exists())
                self.assertFalse(self.manifest.exists())

    def test_staging_preserves_unrelated_files_and_previous_export(self) -> None:
        sibling = self.root / "pricing.parquet.partial"
        sibling.write_bytes(b"unrelated")
        self.export()
        self.assertEqual(sibling.read_bytes(), b"unrelated")
        self.parquet.write_bytes(b"previous-parquet")
        self.manifest.write_bytes(b"previous-manifest")
        with patch.object(EXPORTER, "write_json", side_effect=OSError("write failed")):
            with self.assertRaisesRegex(OSError, "write failed"):
                EXPORTER.export_parquet(self.raw, self.parquet, self.manifest, "USD", 1, 2, 2, True)
        self.assertEqual(self.parquet.read_bytes(), b"previous-parquet")
        self.assertEqual(self.manifest.read_bytes(), b"previous-manifest")

    def test_even_overwrite_rejects_aliasing_source_or_artifact(self) -> None:
        for target in (self.parquet, self.raw / "manifest.json", self.raw / "skus.jsonl"):
            with self.subTest(target=target), self.assertRaisesRegex(ValueError, "Outputs|distinct"):
                EXPORTER.export_parquet(self.raw, self.parquet, target, "USD", 1, 2, 2, True)
            self.assertFalse(self.parquet.exists())

    def test_manifest_rename_failure_rolls_back_existing_and_new_exports(self) -> None:
        replace = Path.replace

        def refuse_manifest(path, target):
            if target == self.manifest:
                raise PermissionError("locked manifest")
            return replace(path, target)

        for previous in (False, True):
            with self.subTest(previous=previous):
                if previous:
                    self.parquet.write_bytes(b"previous-parquet")
                    self.manifest.write_bytes(b"previous-manifest")
                with patch.object(Path, "replace", refuse_manifest):
                    with self.assertRaisesRegex(PermissionError, "locked manifest"):
                        EXPORTER.export_parquet(self.raw, self.parquet, self.manifest, "USD", 1, 2, 2, previous)
                if previous:
                    self.assertEqual(self.parquet.read_bytes(), b"previous-parquet")
                    self.assertEqual(self.manifest.read_bytes(), b"previous-manifest")
                else:
                    self.assertFalse(self.parquet.exists())
                    self.assertFalse(self.manifest.exists())
                self.assertFalse(list(self.root.glob(".pricing-backup-*")))

    def test_double_failure_preserves_old_catalog_for_manual_recovery(self) -> None:
        self.parquet.write_bytes(b"previous-parquet")
        self.manifest.write_bytes(b"previous-manifest")
        replace = Path.replace

        def refuse_manifest_and_restore(path, target):
            if target == self.manifest or path.parent.name.startswith(".pricing-backup-"):
                raise PermissionError("file locked")
            return replace(path, target)

        with patch.object(Path, "replace", refuse_manifest_and_restore):
            with self.assertRaisesRegex(RuntimeError, "Previous catalog preserved") as failure:
                EXPORTER.export_parquet(self.raw, self.parquet, self.manifest, "USD", 1, 2, 2, True)
        [backup] = self.root.glob(".pricing-backup-*/pricing.parquet")
        self.assertIn(str(backup.resolve()), str(failure.exception))
        self.assertEqual(backup.read_bytes(), b"previous-parquet")
        self.assertEqual(self.manifest.read_bytes(), b"previous-manifest")

    def test_repeated_page_tokens_fail_without_an_unbounded_download(self) -> None:
        pages = [BytesIO(b'{"skus": [], "nextPageToken": "repeat"}') for _ in range(2)]
        with patch.object(EXPORTER, "urlopen", side_effect=pages) as fetch:
            with self.assertRaisesRegex(RuntimeError, "repeated page token"):
                EXPORTER.fetch_collection(
                    endpoint="skus", collection_key="skus", destination=self.root / "skus.jsonl",
                    page_size=2, headers={}, api_key="",
                )
            self.assertEqual(fetch.call_count, 2)


if __name__ == "__main__":
    unittest.main()
