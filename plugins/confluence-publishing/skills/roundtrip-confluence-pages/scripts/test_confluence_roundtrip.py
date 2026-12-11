"""Offline regression tests for workspace publication and verification."""

from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import confluence_roundtrip as core


class WorkspaceTests(unittest.TestCase):
    def setUp(self) -> None:
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.output = Path(scratch.name) / "page"
        self.client = Mock(base_url="https://example.atlassian.net")
        self.client.labels.return_value = []
        self.client.restrictions.return_value = {}
        self.client.content_state.return_value = None
        self.client.attachments.return_value = []
        self.client.draft_page.return_value = {"id": "17", "status": "current"}
        self.client.page.side_effect = self.page
        self.view = "<p>Document</p>"

    def page(self, page_id: str, representation: str) -> dict:
        values = {
            "storage": "<p>Document</p>",
            "view": self.view,
            "atlas_doc_format": json.dumps({"type": "doc", "version": 1, "content": []}),
        }
        return {
            "id": page_id,
            "status": "current",
            "title": "Document",
            "version": {"number": 2},
            "body": {representation: {"value": values[representation]}},
        }

    def download(self, *, overwrite: bool = False) -> None:
        core.download_page(self.client, "17", self.output, overwrite=overwrite)

    def test_view_evidence_binds_the_original_line_endings(self) -> None:
        self.view = "<p>Document</p>\r\n<p>More</p>\r"
        self.download()
        self.assertEqual(core.validate_workspace(self.output)["status"], "valid")
        self.assertEqual(core.verify_workspace(self.client, self.output)["status"], "verified")
        (self.output / core.VIEW_NAME).write_bytes(b"<p>Document</p>\n<p>More</p>\n")
        with self.assertRaisesRegex(core.ValidationError, "immutable manifest evidence"):
            core.validate_workspace(self.output)

    def test_transient_verification_errors_release_lock_and_allow_retry(self) -> None:
        self.download()
        verification = self.output / core.VERIFY_DIR
        for failure_call in (1, 4):  # First read, then manifest refresh.
            with self.subTest(failure_call=failure_call):
                calls = 0

                def read(page_id: str, representation: str) -> dict:
                    nonlocal calls
                    calls += 1
                    if calls == failure_call:
                        raise core.RoundTripError("sensitive remote details")
                    return self.page(page_id, representation)

                self.client.page.side_effect = read
                with self.assertRaises(core.RoundTripError):
                    core.verify_workspace(self.client, self.output)
                journal = core.load_json(verification / core.JOURNAL_NAME)
                self.assertEqual(journal["status"], "verification-failed")
                self.assertEqual(journal["steps"][-1]["status"], "failed")
                self.assertNotIn("sensitive remote details", json.dumps(journal))
                self.assertFalse((verification / core.OPERATION_LOCK_NAME).exists())
                self.client.page.side_effect = self.page
                self.assertEqual(core.verify_workspace(self.client, self.output)["status"], "verified")

    def test_nested_verification_leaves_the_upload_lock_to_its_owner(self) -> None:
        self.download()
        lock = core._acquire_operation_lock(self.output, "upload")
        self.client.page.side_effect = core.RoundTripError("interrupted")
        with self.assertRaises(core.RoundTripError):
            core.verify_workspace(self.client, self.output, operation_id="upload")
        self.assertEqual(core.load_json(lock)["operation_id"], "upload")

    def test_download_does_not_erase_a_directory_that_appeared_in_flight(self) -> None:
        def concurrent_download(_: str) -> list:
            self.output.mkdir()
            (self.output / "notes").write_bytes(b"keep")
            return []

        self.client.attachments.side_effect = concurrent_download
        with self.assertRaises(core.ConflictError):
            self.download()
        self.assertEqual((self.output / "notes").read_bytes(), b"keep")

    def test_overwrite_refuses_unrelated_or_busy_workspaces(self) -> None:
        self.output.mkdir()
        notes = self.output / "notes"
        notes.write_bytes(b"keep")
        with self.assertRaises(core.ValidationError):
            self.download(overwrite=True)
        self.assertEqual(notes.read_bytes(), b"keep")
        notes.unlink()
        self.download(overwrite=True)
        with self.assertRaises(core.ValidationError):
            core.download_page(self.client, "99", self.output, overwrite=True)
        lock = core._acquire_operation_lock(self.output, "active")
        with self.assertRaises(core.ConflictError):
            self.download(overwrite=True)
        self.assertEqual(core.load_json(lock)["operation_id"], "active")

    def test_failed_replacement_restores_local_edits(self) -> None:
        # Exercise a noncanonical parent even when TEMP uses long path names.
        parent = self.output.parent
        self.output = parent / ".." / parent.name / self.output.name
        self.download()
        publication_target = self.output.resolve(strict=True)
        storage = self.output / core.STORAGE_NAME
        storage.write_bytes(b"<p>Review pending</p>")
        original_replace = Path.replace

        def fail_publication(source: Path, target: Path) -> Path:
            if ".download-" in source.name and target == publication_target:
                raise OSError("publication failed")
            return original_replace(source, target)

        with patch.object(Path, "replace", fail_publication):
            with self.assertRaisesRegex(OSError, "publication failed"):
                self.download(overwrite=True)
        self.assertEqual(storage.read_bytes(), b"<p>Review pending</p>")
        self.download(overwrite=True)
        self.assertEqual(storage.read_bytes(), b"<p>Document</p>")
        self.assertEqual(list(self.output.parent.iterdir()), [self.output])

    def test_overwrite_detects_edits_during_download(self) -> None:
        self.download()
        storage = self.output / core.STORAGE_NAME

        def edit(_: str) -> list:
            storage.write_bytes(b"<p>Do not discard these edits</p>")
            return []

        self.client.attachments.side_effect = edit
        with self.assertRaisesRegex(core.ConflictError, "changed during download"):
            self.download(overwrite=True)
        self.assertEqual(storage.read_bytes(), b"<p>Do not discard these edits</p>")

    def test_overwrite_rejects_a_different_tenant_before_network_access(self) -> None:
        self.download()
        self.client.reset_mock()
        self.client.base_url = "https://other.atlassian.net"
        with self.assertRaisesRegex(core.ValidationError, "different Confluence tenant"):
            self.download(overwrite=True)
        self.client.page.assert_not_called()


if __name__ == "__main__":
    unittest.main()
