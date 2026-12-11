"""Offline checks for the bundled provider guides and exact citation matching."""

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import check_sources as sources


SPECIALISTS = {
    "chatgpt-desktop-plugin-ui": "openai",
    "codex-plugin-ui": "openai",
    "code-native-plugin-ui": "anthropic",
    "desktop-chat-plugin-ui": "anthropic",
    "gemini-enterprise-ui": "google",
    "pi-extension-ui": "pi",
}


class ProviderGuides(unittest.TestCase):
    def test_all_routes_have_official_sources(self):
        providers = sources.provider_sources()
        expected = set(SPECIALISTS.values()) | {
            "github", "microsoft", "opencode", "standards", "cursor", "grok",
            "kiro", "perplexity", "devin", "openhands", "openclaw", "hermes",
            "nanoclaw", "command-code",
        }
        self.assertTrue(expected <= providers.keys())
        catalog = sources.catalog()
        for key, urls in providers.items():
            with self.subTest(provider=key):
                self.assertTrue(urls)
                self.assertFalse(urls - catalog)
        for name in ("providers.md", "other-clients.md", "opencode.md", "copilot-limits.md"):
            text = (sources.BUNDLE / "references" / name).read_text(encoding="utf-8")
            self.assertFalse(sources.extract_urls(text) - catalog, name)

    def test_self_contained_specialists_match_the_comparison(self):
        providers = sources.provider_sources()
        for skill, provider in SPECIALISTS.items():
            with self.subTest(skill=skill):
                root = sources.BUNDLE.parent / skill
                self.assertIn("(references/provider.md)", (root / "SKILL.md").read_text(encoding="utf-8"))
                guide = (root / "references/provider.md").read_text(encoding="utf-8")
                urls = sources.extract_urls(guide)
                self.assertTrue(urls)
                self.assertFalse(urls - providers[provider])

    def test_local_reference_targets(self):
        for root in [sources.BUNDLE, *(sources.BUNDLE.parent / skill for skill in SPECIALISTS)]:
            for path in [root / "SKILL.md", *root.glob("references/provider*.md"),
                         *root.glob("references/other-clients.md"), *root.glob("references/opencode.md")]:
                for link in re.findall(r"\]\(([^)]+)\)", path.read_text(encoding="utf-8")):
                    if link.startswith(("https://", "#")):
                        continue
                    target = (path.parent / link.split("#")[0]).resolve()
                    self.assertTrue(target.is_relative_to(root) and target.exists(), (path, link))

    def test_standalone_lookup(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = root / "scripts/check_sources.py"
            script.parent.mkdir()
            shutil.copyfile(sources.__file__, script)
            shutil.copytree(sources.BUNDLE / "references", root / "references")
            result = subprocess.run(
                [sys.executable, str(script), "--list-sources", "--provider", "OpenAI"],
                cwd=root, text=True, capture_output=True, check=True,
            )
            data = json.loads(result.stdout)
            self.assertEqual(data["provider"], "openai")
            self.assertIn("https://developers.openai.com/plugins/build/plugins", data["sources"])
            self.assertNotIn("https://claude.com/docs/plugins/build", data["sources"])


class CitationChecks(unittest.TestCase):
    def test_non_primary_claims_cannot_be_explicitly_allowed(self):
        for url in (
            "https://@developers.openai.com/plugins/build/plugins",
            "https://platform.claude.com:/docs",
            "https://antigravity.google.example.org/docs/build-plugins/",
            "https://docs.pi.dev.example.org/latest/tui",
            "https://opencode.ai:443/docs/skills/",
            "https://github.com/nanocoai/other",
            "https://github.com/anomalyco/opencode-copy",
            "http://agentskills.io/specification",
        ):
            with self.subTest(url=url):
                self.assertIsNone(sources.primary_family(url))
                self.assertIsNotNone(sources.source_family(url))
        self.assertIsNone(sources.source_family("https://example.com/reference"))

    def test_preserve_urls_in_tables_and_duplicate_json_fields(self):
        left = "https://claude.com/docs/plugins/build"
        right = "HTTPS://opencode.ai/docs/skills/"
        self.assertEqual(sources.extract_urls(f"|{left}|{right}|"), {left, right})
        self.assertEqual(sources.extract_json_urls(f'{{"a":"{left}","a":"{right}"}}'), {left, right})

    def test_report_detects_wrong_paths_and_suggests_canonical_domain(self):
        valid = "https://docs.pi.dev/latest/cli"
        lookalike = "https://docs.pi.dev.invalid/latest/cli"
        changed = "https://docs.pi.dev/latest/no-such-guide"
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "report.md"
            report.write_text(f"|{valid}|{lookalike}|{changed}|", encoding="utf-8")
            for name in ("check_sources.py", "check_reports.py"):
                with self.subTest(checker=name):
                    result = subprocess.run(
                        [sys.executable, str(Path(__file__).with_name(name)), "--fail-on-findings", str(report)],
                        text=True, capture_output=True,
                    )
                    self.assertEqual(result.returncode, 1, result.stderr)
                    findings = {row["url"]: row for row in json.loads(result.stdout)["findings"]}
                    self.assertEqual(set(findings), {lookalike, changed})
                    self.assertIn(valid, findings[lookalike]["exact_candidates"])


if __name__ == "__main__":
    unittest.main()
