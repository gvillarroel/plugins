"""Offline build, validation, and standalone retrieval regressions."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import _specialized_skill as expert


SCRIPTS = Path(__file__).resolve().parent
TEMPLATES = SCRIPTS.parent / "assets" / "expert-template"


class SpecializedSkillTests(unittest.TestCase):
    def setUp(self) -> None:
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.knowledge = self.root / "knowledge"
        semantic = self.knowledge / "semantic"
        semantic.mkdir(parents=True)
        (self.knowledge / "index.md").write_text("# Index", encoding="utf-8")
        (semantic / "build-report.json").write_text(
            '{"status":"pass","valid":true,"summary":{"records":4}}', encoding="utf-8"
        )
        self.ledger = semantic / "records.jsonl"
        self.records = []
        for source_id, record_id, repetitions in (
            ("b", "3", 1), ("b", "2", 2), ("a", "1", 2), ("a", "0", 2)
        ):
            body = "Line\u2028and paragraph\u2029separators\u0085" + " needle" * repetitions
            path = f"concept-{record_id}.md"
            (self.knowledge / path).write_text(body, encoding="utf-8")
            self.records.append({
                "source_id": source_id,
                "record_id": record_id,
                "body": body,
                "concept_path": path,
                "concept_type": "note",
            })
        self.ledger.write_bytes(
            b"\r\n".join(json.dumps(row, ensure_ascii=False).encode() for row in self.records)
        )
        self.guidance = self.root / "guide.md"
        self.guidance.write_text(
            "# Notes\n## Scope\nRead the local notes in this collection.\n"
            "## Application workflow\nSearch for the topic and open the cited record.\n"
            "## Decision rules\nAnswer only questions explicitly addressed in the notes.\n"
            "## Evidence and limits\nCite the record and explain gaps in coverage.\n",
            encoding="utf-8",
        )

    def run_cli(self, script: Path, *args: object, success: bool = True) -> dict | str:
        result = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(script), *map(str, args)],
            capture_output=True, encoding="utf-8", cwd=self.root, timeout=30,
        )
        if success:
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("Traceback", result.stderr)
        return result.stderr

    def build(self, name: str, *options: object, success: bool = True) -> dict | str:
        return self.run_cli(
            SCRIPTS / "build_specialized_skill.py",
            self.knowledge, self.root / name, "--name", name,
            "--guidance", self.guidance,
            "--description", "Answers questions about notes using exact local evidence.",
            *options, success=success,
        )

    def test_streaming_hash_preserves_the_original_digest_format(self) -> None:
        (self.knowledge / "large.bin").write_bytes(b"payload" * 400_000)
        digest = hashlib.sha256()
        files = sorted(
            (p for p in self.knowledge.rglob("*") if p.is_file()),
            key=lambda p: p.relative_to(self.knowledge).as_posix(),
        )
        for path in files:
            data = path.read_bytes()
            digest.update(path.relative_to(self.knowledge).as_posix().encode() + b"\0")
            digest.update(str(len(data)).encode() + b"\0" + data + b"\0")
        with patch.object(Path, "read_bytes", side_effect=AssertionError("whole file read")):
            binding = expert.validate_knowledge(self.knowledge)
        self.assertEqual(binding.tree, expert.TreeBinding(digest.hexdigest(), len(files)))

    def test_unicode_record_round_trips_through_every_standalone_helper(self) -> None:
        questions = self.root / "questions.jsonl"
        questions.write_text(
            '{"id":"one","question":"Find\u2028needle","qrels":{"sources":["a"]}}',
            encoding="utf-8",
        )
        for name, options in (
            ("lexical", []),
            ("bm25", ["--query-template", TEMPLATES / "query_expert_knowledge_trace_bm25.py"]),
            ("hybrid", ["--query-template", TEMPLATES / "query_expert_knowledge_trace_classical_hybrid.py"]),
            ("profile", [
                "--retrieval-profile", "retrospective-supervised-ngram",
                "--profile-dataset-id", "offline", "--profile-qrel-key", "sources",
                "--profile-identity-mode", "source-id", "--profile-questions", questions,
                "--acknowledge-exposed-qrels",
            ]),
        ):
            with self.subTest(name=name):
                build = self.build(name, *options)
                check = self.build(name, *options, "--check")
                self.assertEqual(build["tree_sha256"], check["tree_sha256"])
                result = self.run_cli(
                    self.root / name / "scripts" / "query_expert_knowledge.py",
                    "get", "--source-id", "a", "--record-id", "1", "--show-content",
                )
                self.assertEqual(result["result"]["body"], self.records[2]["body"])

    def test_lexical_limit_preserves_score_identity_order_and_filters(self) -> None:
        self.build("lexical")
        helper = self.root / "lexical" / "scripts" / "query_expert_knowledge.py"
        results = self.run_cli(helper, "search", "--contains", "NEEDLE needle", "--limit", 2)
        self.assertEqual([(r["record_id"], r["score"]) for r in results["results"]], [("0", 2), ("1", 2)])
        filtered = self.run_cli(
            helper, "search", "--contains", "needle", "--source-id", "b", "--type", "note", "--limit", 1
        )
        self.assertEqual([r["record_id"] for r in filtered["results"]], ["2"])

    def test_manifest_path_substitution_fails_in_validator_and_runtime(self) -> None:
        self.build("lexical")
        root = self.root / "lexical"
        manifest_path = root / "expert-manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["artifacts"]["guidance"]["path"] = "SKILL.md"
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        with self.assertRaisesRegex(expert.SpecializedSkillError, "path drift"):
            expert.validate_generated_skill(root)
        message = self.run_cli(root / "scripts" / "query_expert_knowledge.py", "verify", success=False)
        self.assertIn("path drift", message)

    def test_noncanonical_paths_and_case_colliding_support_are_rejected(self) -> None:
        for path in ("./concept.md", "nested//concept.md", "C:/concept.md", "nested/D:concept.md"):
            with self.subTest(path=path), self.assertRaises(expert.SpecializedSkillError):
                expert._safe_relative_path(path, label="concept_path")
        support = self.root / "QUERY_EXPERT_KNOWLEDGE.PY"
        support.write_text("# Conflicting module", encoding="utf-8")
        message = self.build(
            "lexical", "--query-template", TEMPLATES / "query_expert_knowledge.py",
            "--query-support", support, success=False,
        )
        self.assertIn("reserved query-support basename", message)
        self.assertFalse((self.root / "lexical").exists())

    def test_validator_rejects_redirected_knowledge_and_bound_artifacts(self) -> None:
        self.build("lexical")
        root = (self.root / "lexical").resolve()
        for relative in ("references", "references/knowledge", "SKILL.md", "scripts/query_expert_knowledge.py"):
            # Exercise the guard even on Windows hosts that prohibit creating links.
            with self.subTest(relative=relative), patch.object(
                Path, "is_symlink", lambda path: path == root / relative
            ):
                with self.assertRaisesRegex(expert.SpecializedSkillError, "Symlinks"):
                    expert.validate_generated_skill(root)


if __name__ == "__main__":
    unittest.main()
