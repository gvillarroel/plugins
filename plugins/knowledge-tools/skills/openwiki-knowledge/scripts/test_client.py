"""Exercise the installed clients against a temporary, network-free store."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock

from _runtime import module
from client import KnowledgeError, KnowledgeOperations, complete_result


class ClientTests(unittest.TestCase):
    def test_native_continuation_reassembles_utf8_text_and_json(self):
        with tempfile.TemporaryDirectory() as folder:
            operations = KnowledgeOperations(Path(folder) / "store", io_root=Path(folder) / "io")
            text = "漢字📚\n" * 5000
            for value in (text, {"notes": text}):
                with self.subTest(kind=type(value).__name__):
                    first = operations._bounded(value)
                    self.assertIsNotNone(first["next_offset"])
                    self.assertEqual(complete_result(operations, first), value)

    def test_never_accept_truncated_changed_or_repeated_pages(self):
        with tempfile.TemporaryDirectory() as folder:
            operations = KnowledgeOperations(Path(folder) / "store", io_root=Path(folder) / "io")
            first = operations._bounded("a" * 9000)
            second = operations.call_tool(
                "knowledge_read_result", {"id": first["result_id"], "offset": first["next_offset"]}
            )
            for change in (
                {"next_offset": first["next_offset"]}, {"offset": 0}, {"id": "wrong"},
                {"text": "b" * len(second["text"])}, {"text": second["text"][:-1]},
            ):
                mock = Mock()
                mock.call_tool.return_value = {**second, **change}
                with self.subTest(field=list(change)), self.assertRaises(KnowledgeError):
                    complete_result(mock, first)
                mock.call_tool.assert_called_once()

    def test_windows_pipes_and_bom_requests_preserve_non_latin_keys(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            store = module("store").KnowledgeStore(root / "store")
            store.initialize()
            store.create_collection_key("books-📚")
            request = root / "request.json"
            request.write_text(json.dumps({
                "tool": "knowledge_query", "arguments": {"operation": "list_keys", "parameters": {}}
            }), encoding="utf-8-sig")
            for script, options in (
                ("client.py", ["--operation", "list_keys"]), ("operate.py", ["--request-file", request])
            ):
                with self.subTest(script=script):
                    result = subprocess.run(
                        [sys.executable, "-B", Path(__file__).resolve().with_name(script),
                         "--store", store.root, "--io-root", root / "io", *options],
                        env={**os.environ, "PYTHONIOENCODING": "cp1252"},
                        cwd=root, capture_output=True, timeout=30,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(json.loads(result.stdout.decode("utf-8")), {"keys": ["books-📚"]})


if __name__ == "__main__":
    unittest.main()
