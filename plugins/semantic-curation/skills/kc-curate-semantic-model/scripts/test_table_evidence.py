"""Replay a different domain with a split shipping tariff table."""

import hashlib
import importlib.util
import unittest
from copy import deepcopy

from check_vocabulary_cases import check
from table_evidence import verify_table_row


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


class TableEvidenceTests(unittest.TestCase):
    def setUp(self):
        words = ["Service", "Transport", "Retail", "By rail", "Express", "By road"]
        text = "| Service | Transport |\n|---|---|\n| Retail | By rail |\n| Express | By road |\n"
        owner = {"domain_id": "shipping", "source_id": "tariff"}
        self.doc = {
            **owner,
            "url": "https://example.org/tariffs",
            "sha256": sha("\n\n".join(words)),
            "passages": [{"locator": f"p{i}", "text": w} for i, w in enumerate(words)],
        }
        self.doc["table_source"] = {
            **owner,
            "document_sha256": self.doc["sha256"],
            "source_url": self.doc["url"],
            "retrieved_from": "https://example.org/archive/27",
            "format": "markdown",
            "text": text,
            "sha256": sha(text),
        }
        self.claim = {
            "source_id": "tariff",
            "sha256": self.doc["sha256"],
            "subject_id": "shipment-a",
            "surface": "tariff",
            "axis_id": "transport",
            "value_id": "rail",
            "locator": "p3",
            "quote": "rail",
            "table_row": {
                "structure_sha256": sha(text),
                "structure_url": "https://example.org/archive/27",
                "value_column": "Transport",
                "key": {"column": "Service", "text": "Retail", "locator": "p2"},
            },
        }

    def outcome(self):
        return verify_table_row(self.doc, self.claim)

    def replace_original(self, text):
        self.doc["table_source"].update(text=text, sha256=sha(text))
        self.claim["table_row"]["structure_sha256"] = sha(text)

    @unittest.skipUnless(
        importlib.util.find_spec("markdown_it"), "Markdown table parser required"
    )
    def test_neighbor_and_ambiguous_rows(self):
        self.assertEqual(("verified", "same_captured_table_row"), self.outcome())
        self.claim.update(locator="p5", quote="road")
        self.assertEqual(("rejected", "value_belongs_to_different_row"), self.outcome())
        self.replace_original(
            self.doc["table_source"]["text"] + "| Retail | By sea |\n"
        )
        self.assertEqual(("unknown", "ambiguous_row_key"), self.outcome())

    @unittest.skipUnless(
        importlib.util.find_spec("markdown_it"), "Markdown table parser required"
    )
    def test_no_structural_evidence_from_adjacency_or_code_fences(self):
        table = self.doc["table_source"]["text"]
        for raw in ("Retail\nBy rail\n", "```md\n" + table + "```\n"):
            self.replace_original(raw)
            self.assertEqual(("unknown", "row_not_found"), self.outcome())
        self.replace_original(
            "| Service | Transport | Transport |\n|---|---|---|\n| Retail | By rail | By road |"
        )
        self.assertEqual(("unknown", "ambiguous_column_header"), self.outcome())
        self.replace_original(table)
        self.doc["passages"][0]["text"] = "A list of freight observations"
        self.assertEqual(("unknown", "table_boundaries_unconfirmed"), self.outcome())

    def test_provenance_and_digests(self):
        for key, wrong in [
            ("domain_id", "plants"),
            ("source_id", "bill"),
            ("document_sha256", "0" * 64),
            ("source_url", "https://example.org/other-doc"),
            ("retrieved_from", "https://example.org/old"),
            ("sha256", "1" * 64),
        ]:
            with self.subTest(key=key):
                original = deepcopy(self.doc["table_source"])
                self.doc["table_source"][key] = wrong
                self.assertEqual("rejected", self.outcome()[0])
                self.doc["table_source"] = original
        self.claim["table_row"]["key"]["source_id"] = "another"
        self.assertEqual(("rejected", "foreign_cell_reference"), self.outcome())
        del self.doc["table_source"]
        self.assertEqual(("unknown", "original_structure_unavailable"), self.outcome())

    @unittest.skipUnless(
        importlib.util.find_spec("markdown_it"), "Markdown table parser required"
    )
    def test_required_case_only_counts_structurally_verified_judgments(self):
        ev = {k: self.claim[k] for k in ("source_id", "sha256", "locator", "quote")}
        records = [
            {"kind": "source", "id": "tariff", "title": "Tariff"},
            {
                "kind": "taxonomy",
                "id": "transport",
                "title": "Transport",
                "subtype": "Facet",
                "evidence": ev,
            },
            {
                "kind": "taxonomy",
                "id": "rail",
                "title": "Rail",
                "subtype": "Value",
                "evidence": {**ev, "relation": "broader", "target_id": "transport"},
            },
        ]
        snapshot = {
            "domain": {"id": "shipping", "revision": 2},
            "items": [{**r, "domain_id": "shipping"} for r in records],
        }
        finding = deepcopy(self.claim)
        case = {**deepcopy(self.claim), "id": "retail", "axes": {"transport": ["rail"]}}
        suite = {
            "domain_id": "shipping",
            "axis_subtype": "Facet",
            "value_subtype": "Value",
            "cases": [case],
        }

        def run():
            return check(
                snapshot,
                [self.doc],
                {"domain_id": "shipping", "observations": [finding]},
                suite,
            )

        self.assertTrue(run()["passed"])
        del finding["table_row"]
        self.assertFalse(run()["passed"])
        del case["table_row"]
        self.assertTrue(run()["passed"])
