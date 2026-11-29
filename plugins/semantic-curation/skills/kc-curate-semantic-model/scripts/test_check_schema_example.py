import io
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from zipfile import ZipFile

from check_schema_example import run, sha


class SchemaExampleTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.args = SimpleNamespace(
            archive=root / "topic.zip",
            example=root / "example.json",
            domain="seeds",
            topic="freight",
            revision=12,
            archive_sha256="",
            replace_if_sha256=None,
        )
        self.identity = {
            "domain_id": "seeds",
            "topic_id": "freight",
            "analysis_revision": 12,
        }
        self.review = {
            "aliases": [],
            "concepts": [
                {"id": "load", "role": "schema", "reason": "Appears on a manifest."}
            ],
            "relations": [],
        }
        self.files = {
            "analysis.json": {**self.identity, "model": {"schema_review": self.review}},
            "domain-model.json": {"schema_review": self.review},
            "schema-review.json": self.review,
            "schema-validation.json": {
                **self.identity,
                "status": "passed",
                "issue_count": 0,
            },
            "publication-review.json": {"status": "passed"},
        }
        self.pack()
        old = {
            "domain_id": "seeds",
            "topic_id": "freight",
            "schema_review": {**self.review, "concepts": []},
        }
        self.args.example.write_text(json.dumps(old), encoding="utf-8")

    def pack(self):
        buffer = io.BytesIO()
        with ZipFile(buffer, "w") as z:
            for path, record in self.files.items():
                z.writestr(path, json.dumps(record))
        self.args.archive.write_bytes(buffer.getvalue())
        self.args.archive_sha256 = sha(buffer.getvalue())

    def test_extract_and_idempotent_full_equality(self):
        first = run(self.args)
        self.assertFalse(first["matches"])
        self.assertEqual(
            [("load",)], [x["identity"] for x in first["changes"]["decisions"]]
        )
        self.args.replace_if_sha256 = first["original_example_sha256"]
        result = run(self.args)
        self.assertTrue(result["written"] and result["matches"])
        self.args.replace_if_sha256 = result["example_sha256"]
        repeated = run(self.args)
        self.assertFalse(repeated["written"])
        self.assertTrue(repeated["changes"]["exact_match"])

    def test_modified_inputs_and_cross_domain_are_rejected(self):
        start = self.args.example.read_bytes()
        for field, value in [
            ("domain", "supplies"),
            ("topic", "returns"),
            ("revision", 11),
            ("archive_sha256", "0" * 64),
            ("replace_if_sha256", "1" * 64),
        ]:
            with self.subTest(field=field):
                old = getattr(self.args, field)
                setattr(self.args, field, value)
                with self.assertRaises(ValueError):
                    run(self.args)
                setattr(self.args, field, old)
                self.assertEqual(start, self.args.example.read_bytes())
        self.files["schema-review.json"] = {
            **self.review,
            "relations": [{"predicate": "new"}],
        }
        self.pack()
        with self.assertRaisesRegex(ValueError, "different copies"):
            run(self.args)

    def test_failed_review_and_duplicate_decisions(self):
        self.files["schema-validation.json"]["issue_count"] = 1
        self.pack()
        with self.assertRaisesRegex(ValueError, "passing"):
            run(self.args)
        self.files["schema-validation.json"]["issue_count"] = 0
        self.review["concepts"] *= 2
        self.pack()
        with self.assertRaisesRegex(ValueError, "Duplicate identity"):
            run(self.args)
