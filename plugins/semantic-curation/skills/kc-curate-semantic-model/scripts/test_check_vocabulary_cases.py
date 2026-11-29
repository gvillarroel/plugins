"""Exercise the review with a separate, non-software domain."""

import hashlib
import unittest
from copy import deepcopy

from check_vocabulary_cases import check, reviewed_attributions


class VocabularyCasesTest(unittest.TestCase):
    def setUp(self):
        text = "The seeds travelled by rail. Their origin was not recorded."
        sha = hashlib.sha256(text.encode()).hexdigest()
        ev = {
            "source_id": "shipment",
            "sha256": sha,
            "locator": "p1",
            "quote": "travelled by rail",
        }
        self.docs = [
            {"domain_id": "seeds", **ev, "passages": [{"locator": "p1", "text": text}]}
        ]

        def record(kind, key, title, subtype=None, parent=None):
            return {
                "domain_id": "seeds",
                "kind": kind,
                "id": key,
                "title": title,
                "description": title,
                "subtype": subtype,
                "evidence": {
                    **ev,
                    "relation": "broader" if parent else None,
                    "target_id": parent,
                },
            }

        self.snapshot = {
            "domain": {"id": "seeds", "revision": 2},
            "items": [
                record("source", "shipment", "Shipment manifest"),
                record("taxonomy", "transport", "Transport", "Facet"),
                record("taxonomy", "origin", "Origin", "Facet"),
                record("taxonomy", "rail", "Rail", "Value", "transport"),
                record("glossary", "rail-freight", "Rail freight"),
            ],
        }
        scope = {
            "subject_id": "shipment-a",
            "surface": "leg-one",
            "source_id": "shipment",
            "sha256": sha,
            "locator": "p1",
        }
        self.findings = {
            "domain_id": "seeds",
            "observations": [
                {
                    **scope,
                    "axis_id": "transport",
                    "value_id": "rail",
                    "quote": ev["quote"],
                }
            ],
        }
        self.suite = {
            "domain_id": "seeds",
            "axis_subtype": "Facet",
            "value_subtype": "Value",
            "cases": [
                {
                    **scope,
                    "id": "known",
                    "axes": {"transport": ["rail"], "origin": []},
                    "glossary": {"RAIL  FREIGHT": "rail-freight"},
                },
                {
                    **scope,
                    "surface": "leg-two",
                    "id": "different-leg",
                    "axes": {"transport": []},
                },
            ],
        }

    def evaluate(self):
        return check(self.snapshot, self.docs, self.findings, self.suite)

    def test_evidence_is_specific_to_the_captured_scope(self):
        result = self.evaluate()
        self.assertTrue(result["passed"])
        self.assertEqual(4, result["questions"])

    def test_absent_route_evidence_differs_from_a_leg_without_movement(self):
        passage = "The reference lot remained in storage. No movement took place."
        doc = self.docs[0]
        doc["passages"].append({"locator":"p2", "text":passage})
        digest = hashlib.sha256("\n\n".join(p["text"] for p in doc["passages"]).encode()).hexdigest()
        for item in self.snapshot["items"]:
            item["evidence"]["sha256"] = digest
        doc["sha256"] = digest
        for row in self.suite["cases"] + self.findings["observations"]:
            row["sha256"] = digest
        scope = dict(subject_id="shipment-a", surface="warehouse", operation_id="stock-check",
                     source_id="shipment", sha256=digest, locator="p2")
        case = dict(**scope, id="reference-lot", axes={"transport":{"disposition":"outside_axis"}, "origin":[]})
        finding = dict(**scope, axis_id="transport", disposition="outside_axis", quote="No movement took place.",
                       rationale="The axis classifies how a shipment moved. This lot stayed in storage.")
        self.suite["cases"].append(case)
        self.findings["observations"].append(finding)
        def result():
            return {r["axis"]:r for r in self.evaluate()["results"] if r["id"]=="reference-lot"}
        readings = result()
        self.assertEqual(readings["origin"]["disposition"],"unknown")
        self.assertEqual(readings["transport"]["disposition"],"outside_axis")
        self.assertEqual(readings["transport"]["scope_evidence"][0]["quote"],finding["quote"])
        self.assertTrue(self.evaluate()["passed"])
        for change in ({"quote":"not in the passage"}, {"domain_id":"foreign"}, {"operation_id":"other"},
                       {"value_id":"rail"}, {"rationale":" "}, {"disposition":"unknown"}):
            with self.subTest(change=change):
                self.findings["observations"][-1] = {**finding, **change}
                self.assertFalse(result()["transport"]["passed"])
        self.findings["observations"][-1] = finding
        case["axes"]["transport"] = []
        self.assertFalse(result()["transport"]["passed"])
        case["axes"]["transport"] = {"disposition":"outside_axis"}
        self.findings["observations"].append(dict(self.findings["observations"][0],
                                                   surface="warehouse", operation_id="stock-check"))
        self.assertEqual(result()["transport"]["disposition"],"conflict")
        self.assertIn("conflicting_axis_applicability", [i["kind"] for i in self.evaluate()["issues"]])
        self.findings["observations"].pop()
        self.findings["observations"].pop()
        self.assertEqual(result()["transport"]["disposition"],"unknown")
        self.assertFalse(result()["transport"]["passed"])

    def test_singular_axis_checks_one_named_operation_independently_of_expected_answers(
        self,
    ):
        case = self.suite["cases"][0]
        self.snapshot["items"].append(
            {**self.snapshot["items"][3], "id": "barge", "title": "Barge"}
        )
        first = self.findings["observations"][0]
        other = {**first, "value_id": "barge"}
        self.findings["observations"].append(other)
        case["axes"]["transport"] = ["rail", "barge"]
        self.assertTrue(
            self.evaluate()["passed"]
        )  # The inventory can support multiple modes.
        self.findings["one_value_per_operation"] = {
            "transport": "One movement of a shipment on one leg."
        }
        self.assertTrue(
            self.evaluate()["passed"]
        )  # No individual movement has been named.
        for row in (case, first, other):
            row["operation_id"] = "transfer-north"
        result = self.evaluate()
        self.assertFalse(result["passed"])
        conflict = next(
            i
            for i in result["issues"]
            if i["kind"] == "conflicting_values_for_operation"
        )
        self.assertEqual({"rail", "barge"}, set(conflict["value_evidence"]))
        self.assertEqual("transfer-north", conflict["operation_id"])
        self.assertFalse(
            next(
                r["passed"]
                for r in result["results"]
                if r.get("axis") == "transport" and r["id"] == "known"
            )
        )
        other["operation_id"] = "transfer-south"
        case["axes"]["transport"] = ["rail"]
        self.suite["cases"].append(
            {
                **case,
                "id": "second-transfer",
                "operation_id": "transfer-south",
                "axes": {"transport": ["barge"]},
            }
        )
        self.assertTrue(self.evaluate()["passed"])
        self.suite["cases"].append(
            {
                **case,
                "id": "unknown-transfer",
                "operation_id": "transfer-west",
                "axes": {"transport": []},
            }
        )
        self.assertTrue(self.evaluate()["passed"])
        other.update(operation_id="transfer-north", basis="documented_option")
        self.suite["cases"][-2].update(
            operation_id="transfer-north", basis="documented_option"
        )
        self.assertTrue(self.evaluate()["passed"])

    def test_same_named_operation_can_have_conflicting_witnesses_at_distinct_passages(
        self,
    ):
        self.bind_topic()
        self.findings["one_value_per_operation"] = {
            "transport": "One recorded movement."
        }
        case = self.suite["cases"][0]
        original = self.findings["observations"][0]
        original["operation_id"] = case["operation_id"] = "departure"
        # Both quotes are present in one independently verified document version.
        parts = [
            {"locator": "p1", "text": "The seeds travelled by rail."},
            {"locator": "p2", "text": "A barge moved the seeds."},
        ]
        sha = hashlib.sha256("\n\n".join(r["text"] for r in parts).encode()).hexdigest()
        self.docs[0].update(sha256=sha, passages=parts)
        self.snapshot["ontology_models"]["distribution"]["sources"][0]["sha256"] = sha
        for item in self.snapshot["items"]:
            item["evidence"]["sha256"] = sha
        self.snapshot["items"].append(
            {**self.snapshot["items"][3], "id": "barge", "title": "Barge"}
        )
        for row in self.suite["cases"] + self.findings["observations"]:
            row["sha256"] = sha
        self.findings["observations"].append(
            {
                **original,
                "locator": "p2",
                "quote": parts[1]["text"],
                "value_id": "barge",
            }
        )
        result = self.evaluate()
        self.assertFalse(result["passed"])
        problem = result["issues"][0]
        self.assertEqual("conflicting_values_for_operation", problem["kind"])
        self.assertEqual("p2", problem["value_evidence"]["barge"][0]["locator"])
        self.findings["one_value_per_operation"] = {"no-such-axis": "One movement."}
        with self.assertRaisesRegex(ValueError, "verified axis"):
            self.evaluate()

    def test_wrong_parent_and_false_quote_fail(self):
        self.snapshot["items"][3]["evidence"]["target_id"] = "origin"
        result = self.evaluate()
        self.assertFalse(result["passed"])
        self.assertEqual("invalid_taxonomy_membership", result["issues"][0]["kind"])
        self.findings["observations"][0]["quote"] = "transported by sea"
        self.assertEqual("unverified_judgment", self.evaluate()["issues"][0]["kind"])

    def test_homonyms_and_changed_text_are_detected(self):
        extra = deepcopy(self.snapshot["items"][-1])
        extra["id"] = "duplicate"
        self.snapshot["items"].append(extra)
        self.assertFalse(self.evaluate()["passed"])
        self.docs[0]["passages"][0]["text"] = "The shipment left by sea."
        with self.assertRaisesRegex(ValueError, "hash"):
            self.evaluate()

    def test_registered_acronyms_preserve_collisions_and_domain_boundaries(self):
        base = self.snapshot["items"][-1]
        for domain, key, title in [
            ("seeds", "goods", "Rail freight (RF)"),
            ("seeds", "cost", "Rail fare (RF)"),
            ("seeds", "qualified", "Plant inspection (US)"),
            ("seeds", "other", "Lot tracking"),
            ("payments", "routing", "Routing fee (RF)"),
        ]:
            self.snapshot["items"].append(
                dict(base, domain_id=domain, id=key, title=title)
            )
        self.suite["cases"][0]["glossary"] = {
            "ＲＦ": ["goods", "cost"],
            "Rail freight": ["rail-freight", "goods"],
            "Rail freight (RF)": "goods",
            "rail  FARE": "cost",
            "Routing fee": [],
            "US": [],
            "LT": [],
        }
        result = self.evaluate()
        self.assertTrue(result["passed"])
        rows = {row["term"]: row for row in result["results"] if "term" in row}
        self.assertEqual("ambiguous", rows["ＲＦ"]["resolution"])
        self.assertEqual("unique", rows["Rail freight (RF)"]["resolution"])
        self.assertEqual("unmatched", rows["US"]["resolution"])
        self.suite["cases"][0]["glossary"]["ＲＦ"] = "goods"
        self.assertFalse(self.evaluate()["passed"])

    def test_acronym_without_a_valid_pinned_definition_remains_unmatched(self):
        row = deepcopy(self.snapshot["items"][-1])
        row.update(id="case-file", title="Case file (CF)")
        row["evidence"]["quote"] = "A quotation from another document."
        self.snapshot["items"].append(row)
        self.suite["cases"][0]["glossary"] = {"CF": [], "Case file": []}
        self.assertTrue(self.evaluate()["passed"])
        self.suite["cases"][0]["glossary"]["CF"] = ["case-file", "case-file"]
        with self.assertRaisesRegex(ValueError, "distinct"):
            self.evaluate()

    def test_attribution_uses_local_context_and_registered_name(self):
        source, sha = "grower-guide", "c" * 64
        subjects = {"seeds": {"id": "seeds", "label": "Seed lot"}}
        sources = {source: {"sha256": sha}}
        locators = ["#north · 1", "#north · 2", "#north · 3", "#south · 4"]
        positions = {(source, sha, k): i for i, k in enumerate(locators)}
        passages = {k: "Seed lot A moved by rail." for k in positions}
        original = {
            "subject_id": "seeds",
            "surface": "rail-shipment",
            "source_id": source,
            "sha256": sha,
            "locator": locators[2],
            "quote": "Seed lot A moved by rail.",
            "rationale": "The seed lot is the object of the shipment.",
        }
        for index, valid in [(0, False), (1, True), (2, True), (3, False)]:
            with self.subTest(anchor=index):
                _, issues = reviewed_attributions(
                    [{**original, "anchor_locator": locators[index]}],
                    "seeds",
                    "shipments",
                    subjects,
                    sources,
                    passages,
                    positions,
                )
                self.assertEqual(valid, not issues)
        subjects["seeds"]["label"] = "Seed lo"
        _, issues = reviewed_attributions(
            [{**original, "anchor_locator": locators[2]}],
            "seeds",
            "shipments",
            subjects,
            sources,
            passages,
            positions,
        )
        self.assertEqual("invalid_subject_attribution", issues[0]["kind"])

    def bind_topic(self):
        self.findings["topic_id"] = self.suite["topic_id"] = "distribution"
        self.snapshot["ontology_models"] = {
            "distribution": {
                "domain_id": "seeds",
                "topic_id": "distribution",
                "analysis_revision": 1,
                "subjects": [{"id": "shipment-a"}, {"id": "shipment-b"}],
                "sources": [
                    {
                        "source_id": "shipment",
                        "sha256": self.docs[0]["sha256"],
                        "status": "analyzed",
                        "observations": [{"subject_id": "shipment-a"}],
                    }
                ],
            }
        }

    def test_topic_coverage_and_unbound_inventories(self):
        self.assertEqual(
            self.evaluate()["scope"], {"mode": "domain_only", "topic_id": None}
        )
        self.bind_topic()
        result = check(
            self.snapshot, self.docs, self.findings, self.suite, topic_id="distribution"
        )
        self.assertTrue(result["passed"])
        scope = result["scope"]
        self.assertEqual((scope["domain_revision"], scope["analysis_revision"]), (2, 1))
        self.assertEqual(scope["subjects_without_cases"], ["shipment-b"])
        self.assertEqual(scope["subject_coverage"]["shipment-a"]["unknown_answers"], 2)
        self.assertEqual(scope["distinct_case_sources"], 1)
        for group, key in [(self.findings, "observations"), (self.suite, "cases")]:
            for row in group[key]:
                row["subject_id"] = "shipment-b"
        result = self.evaluate()
        self.assertFalse(result["passed"])
        self.assertEqual(0, result["scope"]["subjects_with_cases"])
        self.assertTrue(
            all(
                not i["checks"]["subject_attributed_to_source"]
                for i in result["issues"]
            )
        )

    def test_independent_product_attribution_and_incidental_name_controls(self):
        self.bind_topic()
        topic = self.snapshot["ontology_models"]["distribution"]
        # The document already describes a different specimen. A named passage can support a new reading.
        topic["subjects"][0]["label"] = "Seeds"
        topic["sources"][0]["observations"] = [
            {"subject_id": "shipment-b", "locator": "p1"}
        ]
        base = {
            k: self.suite["cases"][0][k]
            for k in ("subject_id", "surface", "source_id", "sha256", "locator")
        }
        self.findings["subject_attributions"] = [
            {
                **base,
                "quote": "The seeds travelled by rail.",
                "anchor_locator": "p1",
                "rationale": "The subject of the movement is the seed shipment.",
            }
        ]
        self.suite["cases"] = self.suite["cases"][:1]
        self.assertTrue(self.evaluate()["passed"])
        self.assertEqual(
            [("shipment-a", "shipment")],
            self.evaluate()["scope"]["pairs_without_prior_source_observation"],
        )
        for key, invalid in [
            ("quote", "Their origin"),
            ("quote", "seeds travelled by sea"),
            ("anchor_locator", "p9"),
            ("domain_id", "plants"),
            ("topic_id", "origins"),
            ("rationale", ""),
        ]:
            with self.subTest(key=key, value=invalid):
                bad = deepcopy(self.findings)
                bad["subject_attributions"][0][key] = invalid
                result = check(self.snapshot, self.docs, bad, self.suite)
                self.assertFalse(result["passed"])
                self.assertIn(
                    "invalid_subject_attribution", {i["kind"] for i in result["issues"]}
                )
        # A registered specimen with a prior observation cannot inherit a different reviewed attribution.
        for group, key in [(self.findings, "observations"), (self.suite, "cases")]:
            group[key][0]["subject_id"] = "shipment-b"
        result = self.evaluate()
        self.assertFalse(result["passed"])
        self.assertEqual(
            {"cases", "judgments"}, {i["collection"] for i in result["issues"]}
        )

    def test_observed_configuration_requires_identified_instance_and_its_own_judgment(
        self,
    ):
        self.bind_topic()
        case = self.suite["cases"][0]
        finding = self.findings["observations"][0]
        case["basis"] = finding["basis"] = "documented_option"
        observed = {
            **case,
            "id": "current-configuration",
            "basis": "observed_configuration",
            "axes": {"transport": []},
        }
        self.suite["cases"].append(observed)
        self.assertTrue(self.evaluate()["passed"])
        observed["axes"]["transport"] = ["rail"]
        self.assertFalse(self.evaluate()["passed"])
        # Documenting a feasible railway route cannot establish the route of a particular shipment.
        entry = {**finding, "basis": "observed_configuration"}
        self.findings["observations"].append(entry)
        for name in (None, "shipment-7", "seed"):
            with self.subTest(instance_id=name):
                entry["instance_id"] = observed["instance_id"] = name
                self.assertIn(
                    "missing_instance_evidence",
                    {i["kind"] for i in self.evaluate()["issues"]},
                )
        # An independently cited receipt can identify an actual instance.
        text = (
            "Receipt TX-43: The seeds travelled by rail. Their origin was not recorded."
        )
        sha = hashlib.sha256(text.encode()).hexdigest()
        self.docs[0].update(sha256=sha, passages=[{"locator": "p1", "text": text}])
        for item in self.snapshot["items"]:
            item["evidence"]["sha256"] = sha
        self.snapshot["ontology_models"]["distribution"]["sources"][0]["sha256"] = sha
        for row in self.suite["cases"] + self.findings["observations"]:
            row["sha256"] = sha
        observed["instance_id"] = entry["instance_id"] = "TX-43"
        entry["quote"] = text
        self.assertTrue(self.evaluate()["passed"])
        observed["instance_id"] = "TX-44"
        self.assertFalse(self.evaluate()["passed"])

    def test_cross_topic_rows_and_unregistered_specimens_cannot_pass(self):
        self.bind_topic()
        for key, value in [
            ("subject_id", "plane"),
            ("source_id", "foreign"),
            ("sha256", "0" * 64),
            ("topic_id", "pollination"),
            ("domain_id", "shipping"),
        ]:
            with self.subTest(key=key):
                judgments, suite = deepcopy(self.findings), deepcopy(self.suite)
                judgments["observations"][0][key] = suite["cases"][0][key] = value
                result = check(self.snapshot, self.docs, judgments, suite)
                self.assertFalse(result["passed"])
                self.assertEqual(
                    result["scope"]["subject_coverage"]["shipment-a"]["scenarios"], 1
                )
                self.assertEqual(
                    {
                        i["collection"]
                        for i in result["issues"]
                        if i["kind"] == "invalid_topic_scope"
                    },
                    {"cases", "judgments"},
                )
                self.assertFalse(
                    any(r["passed"] for r in result["results"] if r["id"] == "known")
                )

    def test_explicit_topic_must_match_both_inputs_and_snapshot(self):
        self.bind_topic()
        with self.assertRaisesRegex(ValueError, "selected topic"):
            check(
                self.snapshot,
                self.docs,
                self.findings,
                self.suite,
                topic_id="pollination",
            )
        self.findings["analysis_revision"] = 9
        with self.assertRaisesRegex(ValueError, "revision"):
            self.evaluate()
        del self.findings["analysis_revision"]
        self.snapshot["ontology_models"]["distribution"]["domain_id"] = "other"
        with self.assertRaisesRegex(ValueError, "domain snapshot"):
            self.evaluate()
        del self.findings["topic_id"]
        with self.assertRaisesRegex(ValueError, "selected topic"):
            self.evaluate()


if __name__ == "__main__":
    unittest.main()
