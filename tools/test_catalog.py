"""Regression tests for published skill links and marketplace discovery."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import catalog


def write_skill(path, body):
    path.parent.mkdir(parents=True)
    path.write_text(f"---\nname: {path.parent.name}\ndescription: Example skill.\n---\n\n{body}",
                    encoding="utf-8")


class SkillLinksTest(unittest.TestCase):
    def test_rendered_markdown_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plugin = root / "plugins" / "example"
            entry = plugin / "skills" / "example" / "SKILL.md"
            write_skill(entry, """\
[Guide](<guide (one).md#details> "Guide") and [another reference][guide].
![Preview](preview%20image.png)

[guide]: guide%20%28one%29.md

[Section](#usage), [website](https://example.org/missing),
[remote host](//example.org/missing) and `[inline example](missing.txt)`.

~~~markdown
[Sample](../old-skill/SKILL.md)
~~~
""")
            (entry.parent / "guide (one).md").touch()
            (entry.parent / "preview image.png").touch()
            with patch.object(catalog, "ROOT", root):
                self.assertEqual(catalog.skill_names(plugin), ["example"])
                (entry.parent / "preview image.png").unlink()
                with self.assertRaisesRegex(ValueError, "preview%20image.png"):
                    catalog.skill_names(plugin)

    def test_moved_sibling_in_additional_skill_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            market = root / "marketplaces" / "optional"
            plugin = market / "plugins" / "example"
            write_skill(plugin / "skills" / "main" / "SKILL.md", "Main workflow.")
            entry = plugin / "extra-skills" / "moved" / "SKILL.md"
            write_skill(entry, "| Task | Read |\n|---|---|\n| Compose | [Guide](../old/SKILL.md) |\n")
            (plugin / "plugin.json").write_text(json.dumps({
                "name": "example", "version": "1.0.0", "description": "Example",
                "skills": ["./skills/", "./extra-skills/"],
            }), encoding="utf-8")
            (market / "marketplace.toml").write_text(
                'name="optional"\nowner="Example"\ndisplay_name="Optional"\ndescription="Example"\n[clients]\nexample=["claude","pi"]\n',
                encoding="utf-8")
            with patch.object(catalog, "ROOT", root):
                with self.assertRaises(ValueError) as raised:
                    catalog.build(market)
                self.assertIn(str(entry.relative_to(root)), str(raised.exception))
                self.assertIn("../old/SKILL.md", str(raised.exception))
                write_skill(plugin / "extra-skills" / "old" / "SKILL.md", "Sibling workflow.")
                catalog.build(market)

    def test_link_to_checkout_file_outside_installed_plugin(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plugin = root / "plugins" / "example"
            entry = plugin / "skills" / "example" / "SKILL.md"
            write_skill(entry, "[Guide](../../../separate/guide.md)")
            separate = root / "plugins" / "separate"
            separate.mkdir()
            (separate / "guide.md").touch()
            with patch.object(catalog, "ROOT", root):
                with self.assertRaisesRegex(ValueError, "separate/guide.md"):
                    catalog.skill_names(plugin)


class PackageMetadataTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.plugin = self.root / "plugins" / "example"
        self.enterContext(patch.object(catalog, "ROOT", self.root))
        (self.root / "marketplace.toml").write_text(
            'name="market"\nowner="Example"\ndisplay_name="Example"\ndescription="Example"\n[clients]\nexample=["claude","pi"]\n',
            encoding="utf-8")
        write_skill(self.plugin / "skills/main/SKILL.md", "Main")
        write_skill(self.plugin / "extra/example/SKILL.md", "Example")
        self.manifest = self.plugin / "plugin.json"
        self.package = self.plugin / "package.json"
        self.data = {"name": "example", "description": "Example", "version": "1.2.3",
                     "skills": ["./skills/", "./extra/"]}
        self.manifest.write_text(json.dumps(self.data), encoding="utf-8")

    def test_equivalent_root_spelling_for_skill_and_link_checks(self):
        # Temporary paths on Windows runners may use short names like RUNNER~1.
        # An equivalent non-canonical path exercises the same check on every OS.
        entry = self.plugin / "skills/main/SKILL.md"
        with entry.open("a", encoding="utf-8") as stream:
            stream.write("\n[Example](../../extra/example/SKILL.md)\n")
        alias = self.root / "plugins" / ".."
        with patch.object(catalog, "ROOT", alias):
            catalog.build(alias)

    def test_pi_paths_match_regardless_of_order_or_trailing_slash(self):
        self.package.write_text('{"version":"1.2.3","pi":{"skills":["extra","skills/"]}}')
        catalog.build(self.root)
        self.package.write_text('{"version":"1.2.3","pi":{"skills":["skills/"]}}')
        with self.assertRaisesRegex(ValueError, "Pi skill directories"):
            catalog.build(self.root)

    def test_stale_package_version_and_duplicate_json_keys(self):
        self.package.write_text('{"version":"1.2.2"}')
        with self.assertRaisesRegex(ValueError, "Version mismatch"):
            catalog.build(self.root)
        self.package.write_text('{"version":"1.2.3","pi":{"skills":[],"skills":["skills","extra"]}}')
        with self.assertRaisesRegex(ValueError, "Duplicate field 'skills'"):
            catalog.build(self.root)

    def test_invalid_skill_directories_fail_before_manifest_generation(self):
        for paths in (["skills", "./skills/"], ["../example/skills"], [str(self.plugin / "skills")],
                      [None], [""], {"default": "skills"}):
            with self.subTest(paths=paths):
                self.manifest.write_text(json.dumps({**self.data, "skills": paths}), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "skill directories"):
                    catalog.build(self.root)


class MarketplaceTest(unittest.TestCase):
    def test_clients_keep_specialists_and_scope_the_touch_card(self):
        expected = {"semantic-curation", "semantic-analysis", "semantic-okf",
                    "semantic-graphs", "semantic-search", "knowledge-catalog-maintenance"}
        for client, location in catalog.LOCATIONS.items():
            with self.subTest(client=client):
                entries = json.loads((catalog.ROOT / location).read_bytes())["plugins"]
                names = [item["name"] for item in entries]
                self.assertEqual(len(names), len(set(names)))
                self.assertFalse(expected - set(names))
                self.assertEqual("ui-touch-test" in names, client == "codex")

    def test_specialists_ship_their_own_skills(self):
        expected = {
            "semantic-analysis": {"book-semantic-analysis", "curate-semantic-model",
                                  "extract-ontologies", "extract-with-ontology", "index-knowledge-questions"},
            "semantic-curation": {"knowledge-catalog-curator", "knowledge-catalog-domains"},
            "semantic-okf": {"build-semantic-okf", "consult-semantic-okf",
                             "build-semantic-okf-classical", "visualize-semantic-okf-classical"},
            "semantic-graphs": {"build-semantic-okf-entity-graph", "consult-semantic-okf-entity-graph"},
            "knowledge-authoring": {"open-knowledge-format", "compare-harbor-knowledge-reports"},
            "knowledge-tools": {"open-ontologies"},
            "workflow-engineering": {"pi-durable-evolution"},
        }
        for plugin, required in expected.items():
            with self.subTest(plugin=plugin):
                shipped = catalog.skill_names(catalog.ROOT / "plugins" / plugin)
                self.assertFalse(required - set(shipped))


if __name__ == "__main__":
    unittest.main()
