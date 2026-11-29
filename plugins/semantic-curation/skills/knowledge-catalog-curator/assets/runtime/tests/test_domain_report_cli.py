import json
import subprocess
import sys

from pypdf import PdfReader

from knowledge_catalog.domains import DomainStore, domain_path


def test_report_cli_uses_only_requested_domain_and_preserves_existing_files(tmp_path):
    workspace = DomainStore(domain_path(tmp_path))
    for domain_id, title in (("alpha", "Alpha inventory"), ("beta", "Beta inventory")):
        workspace.request_domain(domain_id, title)
        workspace.domain_action(
            domain_id, "add", 1,
            {"kind": "source", "id": "shared-id", "title": title, "description": f"Unique evidence for {domain_id}."},
        )
    output = tmp_path / "exports" / "alpha.pdf"
    command = [
        sys.executable, "-I", "-m", "knowledge_catalog.cli", "--home", str(tmp_path),
        "domains", "report", "alpha", "--output", str(output),
    ]
    stale = subprocess.run([*command, "--expected-revision", "1"], capture_output=True, text=True)
    assert stale.returncode == 1 and "revision changed" in stale.stderr
    assert not output.exists()

    published = tmp_path / "approved.pdf"
    approved = subprocess.run([*command[:-1], str(published)], check=True, capture_output=True, text=True)
    assert json.loads(approved.stdout)["approval_filter"] == "approved"
    assert "Unique evidence for alpha" not in " ".join(p.extract_text() for p in PdfReader(published).pages)
    completed = subprocess.run([*command, "--approval-filter", "all"], check=True, capture_output=True, text=True)
    result = json.loads(completed.stdout)
    assert result["revision"] == 2 and result["domain_id"] == "alpha"
    assert result["approval_filter"] == "pending_changes"
    original = output.read_bytes()
    assert result["size_bytes"] == len(original)
    report_text = "\n".join(page.extract_text() for page in PdfReader(output).pages).casefold()
    assert "alpha inventory" in report_text and "beta inventory" not in report_text
    assert "unique evidence for alpha" in report_text and "unique evidence for beta" not in report_text

    conflict = subprocess.run([*command, "--expected-revision", "2"], capture_output=True, text=True)
    assert conflict.returncode == 1 and "FileExistsError" in conflict.stderr
    assert output.read_bytes() == original
    assert list(output.parent.iterdir()) == [output]
    assert workspace.open_domain("alpha")["domain"]["revision"] == 2
