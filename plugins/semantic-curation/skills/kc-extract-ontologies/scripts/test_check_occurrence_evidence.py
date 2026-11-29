import hashlib
import json
import unittest

from check_occurrence_evidence import verify


def scanning_log(scope="run"):
    header = "Examples from scanner A." if scope == "example" else "Export for scan-8."
    activity = [
        {"step": "start", "op": {"id": "item-a", "family": "read"}, "scan": "scan-8"},
        {
            "step": "finish",
            "op": {"id": "item-b", "family": "notify"},
            "scan": "scan-8",
        },
        {"step": "finish", "op": {"id": "item-a", "family": "read"}, "scan": "scan-9"},
        {
            "step": "finish",
            "op": {"id": "item-c", "family": "read", "success": False},
            "scan": "scan-8",
        },
    ]
    if scope == "example":
        activity = [e for e in activity if e["scan"] == "scan-8"]
    lines = "\n".join(json.dumps(e) for e in activity)
    source = {
        "domain_id": "sensors",
        "source_id": "manual",
        "sha256": hashlib.sha256((header + "\n\n" + lines).encode()).hexdigest(),
    }
    capture = {
        **source,
        "passages": [
            {"locator": "heading", "text": header},
            {"locator": "stream", "text": lines},
        ],
    }
    kind = {"kind": scope, "locator": "heading", "quote": header}
    if scope == "run":
        kind.update(run_id_field="scan", run_id="scan-8")
    review = {
        **source,
        "scope": kind,
        "event_field": "step",
        "item_id_field": "op.id",
        "events_locator": "stream",
        "claims": [
            {
                "id": "started",
                "event": "start",
                "item_id": "item-a",
                "fields": {"op.family": "read"},
                "expected": scope + "_event",
            },
            {
                "id": "completed",
                "event": "finish",
                "item_id": "item-a",
                "expected": "unknown",
            },
            {
                "id": "completed-c",
                "event": "finish",
                "item_id": "item-c",
                "expected": scope + "_event",
            },
            {
                "id": "successful-c",
                "event": "finish",
                "item_id": "item-c",
                "fields": {"op.success": True},
                "expected": "unknown",
            },
        ],
    }
    return capture, review


class OccurrenceTests(unittest.TestCase):
    def test_run_does_not_borrow_a_different_item_run_or_outcome(self):
        capture, review = scanning_log()
        result = verify(capture, review)
        self.assertTrue(result["passed"])
        self.assertEqual(result["results"][1]["matching_records"], [])
        review["claims"][1]["expected"] = "run_event"
        self.assertFalse(verify(capture, review)["passed"])

    def test_machine_readable_example_is_still_an_example(self):
        capture, review = scanning_log("example")
        self.assertTrue(verify(capture, review)["passed"])
        review["claims"][0]["expected"] = "run_event"
        self.assertFalse(verify(capture, review)["passed"])

    def test_foreign_capture_modified_trace_and_identifier_collision(self):
        for defect in (
            "domain",
            "bytes",
            "foreign-run",
            "field-overlap",
            "duplicate-locator",
            "scope-quote",
            "override",
        ):
            with self.subTest(defect=defect):
                capture, review = scanning_log()
                if defect == "domain":
                    review["domain_id"] = "other"
                if defect == "bytes":
                    capture["passages"][1]["text"] += " "
                if defect == "foreign-run":
                    review["scope"]["run_id"] = "scan-9"
                if defect == "field-overlap":
                    review["scope"]["run_id_field"] = "op.id"
                if defect == "duplicate-locator":
                    capture["passages"][1]["locator"] = "heading"
                if defect == "scope-quote":
                    review["scope"]["quote"] = "Unrelated scope."
                if defect == "override":
                    review["claims"][0]["fields"]["op.id"] = "item-b"
                with self.assertRaises(ValueError):
                    verify(capture, review)
