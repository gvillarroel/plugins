import hashlib
import unittest

from check_glossary_evidence import support_proposal, verify


def example():
    lines = [
        "The float measures the height of the water.",
        "The pole holds the float in place.",
    ]
    digest = hashlib.sha256("\n\n".join(lines).encode()).hexdigest()
    first, other = [
        {"source_id": "manual", "sha256": digest, "locator": f"p{i + 1}", "quote": text}
        for i, text in enumerate(lines)
    ]
    docs = [
        {
            "domain_id": "tides",
            "source_id": "manual",
            "sha256": digest,
            "passages": [
                {"locator": f"p{i + 1}", "text": t} for i, t in enumerate(lines)
            ],
        }
    ]
    definition = "A device for measuring water height."
    snapshot = {
        "domain": {"id": "tides", "revision": 4},
        "items": [
            {"domain_id": "tides", "kind": "source", "id": "manual"},
            {
                "domain_id": "tides",
                "kind": "glossary",
                "id": "float",
                "description": definition,
                "evidence": dict(first),
            },
        ],
    }
    review = {
        "domain_id": "tides",
        "domain_revision": 4,
        "terms": [
            {
                "term_id": "float",
                "definition": definition,
                "claims": [
                    {
                        "id": "measurement",
                        "question": "What does the device measure?",
                        "accepted_witnesses": [dict(first)],
                    }
                ],
            }
        ],
    }
    return snapshot, docs, review, other


class GlossaryEvidenceTests(unittest.TestCase):
    def test_optional_mounting_method_cannot_support_a_required_mount(self):
        snap, docs, review, _ = example()
        text = "The float can be mounted on a pole."
        digest = hashlib.sha256(text.encode()).hexdigest()
        docs[0].update(sha256=digest, passages=[{"locator": "mount", "text": text}])
        primary = {
            "source_id": "manual",
            "sha256": digest,
            "locator": "mount",
            "quote": text,
        }
        entry = review["terms"][0]
        entry["definition"] = "A float that can be mounted on a pole."
        snap["items"][1].update(description=entry["definition"], evidence=primary)
        claim = {
            "id": "mount",
            "question": "Can the float be mounted on a pole?",
            "modality": "possible",
            "accepted_witnesses": [dict(primary, modality="possible")],
        }
        entry["claims"] = [claim]
        self.assertTrue(verify(snap, docs, review)["passed"])
        entry["definition"] = "A float that requires a pole mount."
        snap["items"][1]["description"] = entry["definition"]
        claim.update(
            question="Does the float require a pole mount?", modality="required"
        )
        for basis in ("primary", "corpus"):
            result = verify(snap, docs, review, basis=basis)
            self.assertFalse(result["passed"])
            self.assertEqual(
                result["results"][0]["claims"][0]["modality_conflicts"][0]["locator"],
                "mount",
            )
        with self.assertRaises(ValueError):
            support_proposal(snap, docs, review)

    def test_partial_or_unknown_modality_is_rejected(self):
        for claim_value, passage_value in (
            ("required", None),
            (None, "possible"),
            ("always", "always"),
        ):
            with self.subTest(claim=claim_value, witness=passage_value):
                snap, docs, review, _ = example()
                claim = review["terms"][0]["claims"][0]
                if claim_value:
                    claim["modality"] = claim_value
                if passage_value:
                    claim["accepted_witnesses"][0]["modality"] = passage_value
                with self.assertRaisesRegex(ValueError, "modal review"):
                    verify(snap, docs, review)

    def test_only_a_verified_secondary_claim_produces_a_preview_change(self):
        snap, docs, review, other = example()
        self.assertEqual(support_proposal(snap, docs, review)["changes"], [])
        claim = {
            "id": "support",
            "question": "What holds the float?",
            "accepted_witnesses": [other],
        }
        term = review["terms"][0]
        term["claims"].append(claim)
        plan = support_proposal(snap, docs, review)
        self.assertEqual((plan["domain_id"], plan["expected_revision"]), ("tides", 4))
        [change] = plan["changes"]
        self.assertEqual(change["claim_id"], "support")
        self.assertEqual(
            change["definition_sha256"],
            hashlib.sha256(term["definition"].encode()).hexdigest(),
        )
        self.assertEqual(change["witnesses"], [{"domain_id": "tides", **other}])
        claim["accepted_witnesses"].clear()
        with self.assertRaisesRegex(ValueError, "corpus review"):
            support_proposal(snap, docs, review)

    def test_another_capture_of_the_same_source_cannot_supply_a_claim(self):
        snap, docs, review, other = example()
        snap["items"][0]["document"] = {"sha256": docs[0]["sha256"]}
        text = "The pole also measures pressure."
        old_hash = hashlib.sha256(text.encode()).hexdigest()
        docs.append(
            {
                **docs[0],
                "sha256": old_hash,
                "passages": [{"locator": "p2", "text": text}],
            }
        )
        claim = review["terms"][0]["claims"][0]
        claim["accepted_witnesses"].append({**other, "sha256": old_hash, "quote": text})
        with self.assertRaisesRegex(ValueError, "differs from the local capture"):
            verify(snap, docs, review, basis="corpus")

    def test_full_inventory_rejects_a_partial_review_in_the_selected_domain(self):
        snap, docs, review, _ = example()
        item = snap["items"][1]
        snap["items"].extend(
            [{**item, "id": "pole"}, {**item, "domain_id": "other", "id": "gauge"}]
        )
        self.assertTrue(verify(snap, docs, review)["passed"])
        result = verify(snap, docs, review, require_all_terms=True)
        self.assertFalse(result["passed"])
        self.assertEqual(result["unreviewed_term_ids"], ["pole"])

    def test_secondary_support_is_identifiable_and_keeps_the_primary_check(self):
        snap, docs, review, other = example()
        snap["items"][1]["evidence"] = other
        result = verify(snap, docs, review, basis="corpus", require_all_terms=True)
        self.assertTrue(result["passed"])
        self.assertFalse(result["results"][0]["all_claims_in_primary_citation"])
        claim = result["results"][0]["claims"][0]
        self.assertEqual(claim["supporting_passages"][0]["locator"], "p1")
        snap["items"][1]["evidence"] = {**other, "quote": "A fabricated summary."}
        self.assertFalse(verify(snap, docs, review, basis="corpus")["passed"])
        snap["items"][1]["evidence"] = other
        review["terms"][0]["claims"][0]["accepted_witnesses"] = []
        self.assertFalse(verify(snap, docs, review, basis="corpus")["passed"])

    def test_literal_location_and_answer_are_independent(self):
        snap, docs, review, other = example()
        self.assertTrue(verify(snap, docs, review)["passed"])
        snap["items"][1]["evidence"] = other
        result = verify(snap, docs, review)["results"][0]
        self.assertTrue(result["verbatim_primary_quote"])
        self.assertFalse(result["claims"][0]["covered_by_primary_citation"])

    def test_same_passage_excerpt_must_retain_the_answer(self):
        snap, docs, review, _ = example()
        citation = snap["items"][1]["evidence"]
        citation["quote"] = "The float"
        result = verify(snap, docs, review)["results"][0]
        self.assertTrue(result["verbatim_primary_quote"])
        self.assertFalse(result["passed"])
        citation["quote"] = "The float measures pressure."
        self.assertFalse(
            verify(snap, docs, review)["results"][0]["verbatim_primary_quote"]
        )

    def test_changed_definition_and_unsupported_claim(self):
        snap, docs, review, _ = example()
        review["terms"][0]["claims"].append(
            {
                "id": "ownership",
                "question": "Who owns the device?",
                "accepted_witnesses": [],
            }
        )
        claims = verify(snap, docs, review)["results"][0]["claims"]
        self.assertEqual(
            [c["covered_by_primary_citation"] for c in claims], [True, False]
        )
        snap["items"][1]["description"] += " It also measures salinity."
        self.assertFalse(
            verify(snap, docs, review)["results"][0]["definition_matches_review"]
        )

    def test_foreign_scope_stale_review_or_corrupt_capture(self):
        for case in [
            "domain",
            "revision",
            "foreign_document",
            "foreign_witness",
            "unassigned_source",
            "corrupt_text",
            "duplicate_locator",
        ]:
            with self.subTest(case=case):
                snap, docs, review, _ = example()
                if case == "domain":
                    review["domain_id"] = "engineering"
                if case == "revision":
                    review["domain_revision"] = 3
                if case == "foreign_document":
                    docs[0]["domain_id"] = "engineering"
                if case == "foreign_witness":
                    review["terms"][0]["claims"][0]["accepted_witnesses"][0][
                        "domain_id"
                    ] = "engineering"
                if case == "unassigned_source":
                    snap["items"].pop(0)
                if case == "corrupt_text":
                    docs[0]["passages"][1]["text"] = "changed"
                if case == "duplicate_locator":
                    docs.append(docs[0])
                with self.assertRaises(ValueError):
                    verify(snap, docs, review)


if __name__ == "__main__":
    unittest.main()
