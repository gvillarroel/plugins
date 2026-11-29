import io
import json
import zipfile
from pathlib import Path

import pytest

from knowledge_catalog import domain_skills as skills


def snapshot(name, native=True):
    return {
        "domain": {
            "id": name,
            "title": "Operaciones",
            "revision": 3,
            "binding": f"projects/common-project/locations/us-central1/dataDomains/{name}" if native else "",
        },
        "items": [{"domain_id": name, "id": "common", "kind": "source", "title": f"Orders {name}"}],
    }


def test_offline_originals_project_entrypoints_and_separate_domain_snapshots(tmp_path):
    a = skills.materialize(snapshot("sales"), tmp_path / "a")
    b = skills.materialize(snapshot("risk"), tmp_path / "b", "claude")
    assert a["context_set_target"] != b["context_set_target"]
    fork_files = sum(len(skills.read_skill_files(f"kc-{name}")) for name in skills.SKILLS)
    assert skills.verify(a["workspace"])["files_verified"] == 14 + fork_files
    assert skills.verify(b["workspace"])["files_verified"] == 12 + fork_files
    assert (tmp_path / "b/.claude/skills/discover-assets/SKILL.md").is_file()
    assert not (tmp_path / "b/.agents").exists()
    with zipfile.ZipFile(io.BytesIO(Path(skills.__file__).with_name("data_agent_kit.zip").read_bytes())) as z:
        assert len(z.namelist()) == 10
        for path in z.namelist():
            assert (tmp_path / "a/.knowledge-catalog/google" / path).read_bytes() == z.read(path)
    assert skills.read_workspace(tmp_path / "a", query="orders")["items"][0]["title"] == "Orders sales"
    assert skills.read_workspace(tmp_path / "a", query="risk")["items"] == []
    assert (
        skills.read_workspace(tmp_path / "b", kind="source", item_id="common")["item"]["title"]
        == "Orders risk"
    )
    with pytest.raises(ValueError):
        skills.read_workspace(tmp_path / "b", kind="operator", item_id="common")
    with pytest.raises(FileExistsError):
        skills.materialize(snapshot("risk"), tmp_path / "a")
    assert skills.verify(tmp_path / "a")["domain_id"] == "sales"


def test_local_editions_materialize_with_the_snapshots_revision_and_survive_package_updates(
    tmp_path, monkeypatch
):
    files = {"SKILL.md": b"local operating procedure", "references/sample.md": b"example"}
    monkeypatch.setattr(skills, "read_skill_files", lambda name: files.copy())
    root = tmp_path / "current"
    with pytest.raises(ValueError, match="revision"):
        skills.materialize(snapshot("risk"), root, expected_revision=2)
    assert not root.exists()
    skills.materialize(snapshot("risk"), root, expected_revision=3)
    guide = root / ".knowledge-catalog/skills/kc-discover-assets/SKILL.md"
    assert guide.read_bytes() == files["SKILL.md"]
    wrapper = (root / ".claude/skills/discover-assets/SKILL.md").read_text()
    assert "skills/kc-discover-assets/SKILL.md" in wrapper and "risk" in wrapper
    files["SKILL.md"] = b"edited working edition"
    assert skills.verify(root)["valid"]
    newer = tmp_path / "new"
    skills.materialize(snapshot("risk"), newer, expected_revision=3)
    assert (newer / guide.relative_to(root)).read_bytes() == files["SKILL.md"]
    guide.write_bytes(b"snapshot changed")
    with pytest.raises(ValueError, match="edition pinned"):
        skills.verify(root)


def test_original_only_workspaces_remain_verifiable(tmp_path, monkeypatch):
    root = tmp_path / "legacy"
    saved = snapshot("risk")
    scope = {**skills._scope(saved), "hosts": ["claude"]}
    for relative, data in {
        **skills._files(scope, ["claude"]),
        ".knowledge-catalog/scope.json": skills._json(scope).encode(),
        ".knowledge-catalog/snapshot.json": skills._json(saved).encode(),
    }.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    monkeypatch.setattr(
        skills, "read_skill_files", lambda name: pytest.fail("legacy workspace needs no fork")
    )
    assert skills.verify(root)["files_verified"] == 12


def test_mixed_snapshot_and_tampered_workflows_fail(tmp_path):
    data = snapshot("sales")
    data["items"][0]["domain_id"] = "risk"
    with pytest.raises(ValueError):
        skills.materialize(data, tmp_path / "a")
    assert not (tmp_path / "a").exists()
    skills.materialize(snapshot("sales", native=False), tmp_path / "a", "codex")
    scope = json.loads((tmp_path / "a/.knowledge-catalog/scope.json").read_bytes())
    assert scope["context_set_target"] == ""
    original = tmp_path / "a/.knowledge-catalog/google/skills/curate-context/references/validate.md"
    original.write_text("changed")
    with pytest.raises(ValueError, match="revision"):
        skills.verify(tmp_path / "a")
    record = tmp_path / "a/.knowledge-catalog/snapshot.json"
    record.write_text(record.read_text().replace("Orders sales", "Other"), encoding="utf-8")
    with pytest.raises(ValueError, match="scope"):
        skills.read_workspace(tmp_path / "a")


def test_offline_validation_of_real_kcmd_target_and_foreign_or_ambiguous_manifest(tmp_path):
    result = skills.materialize(snapshot("sales"), tmp_path / "a")
    manifest = tmp_path / "a/catalog.yaml"
    valid = "scope: entryGroup." + result["context_set_target"] + "\nlayout: okf\n"
    manifest.write_text(valid, encoding="utf-8")
    assert skills.verify(tmp_path / "a")["valid"]
    for bad in (
        valid.replace("ctx-sales", "ctx-risk"),
        valid + "scope: other\n",
        valid.replace("okf", "standard"),
        valid + "other: scope\n",
    ):
        manifest.write_text(bad, encoding="utf-8")
        with pytest.raises(ValueError, match="target"):
            skills.verify(tmp_path / "a")


def test_cli_can_read_saved_domain_without_cloud(tmp_path, capsys):
    from knowledge_catalog.domains import DomainStore, domain_path

    store = DomainStore(domain_path(tmp_path / "state"))
    store.request_domain("sales", "Negocio")
    root = tmp_path / "workspace"
    skills.main(["init", "sales", "--home", str(tmp_path / "state"), "--output", str(root)])
    assert json.loads(capsys.readouterr().out)["skills"] == ["discover-assets", "curate-context"]
    skills.main(["verify", str(root)])
    assert json.loads(capsys.readouterr().out)["valid"]
    skills.main(["search", str(root), "Orders"])
    assert json.loads(capsys.readouterr().out)["items"] == []
