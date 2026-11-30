import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


CHECK = Path(__file__).with_name("check_skill_surface.py")


class SkillSurfaceTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)

    def plugin(self, name, *skills):
        root = self.base / name
        root.mkdir()
        for skill in skills:
            directory = root / "skills" / skill
            directory.mkdir(parents=True)
            (directory / "SKILL.md").write_text(f"# {skill}\n", encoding="utf-8")
        return root

    def run_check(self, *args):
        return subprocess.run([sys.executable, str(CHECK), *map(str, args)],
                              capture_output=True, text=True, check=False)

    def test_identical_and_distinct_helpers_across_three_plugins(self):
        left = self.plugin("left", "open")
        same = self.plugin("same", "open")
        variant = self.plugin("variant", "open")
        for root, content in [(left, b"\x00a"), (same, b"\x00a"), (variant, b"\x00b")]:
            assets = root / "skills/open/assets"
            assets.mkdir()
            (assets / "helper.bin").write_bytes(content)
        args = (left, "--compare", same, variant, "--expect", "open")
        result = self.run_check(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.count("Identical tree: open"), 1)
        self.assertEqual(result.stdout.count("Distinct variants: open"), 2)
        self.assertIn("assets/helper.bin", result.stdout)
        reverse = self.run_check(left, "--expect", "open", "--compare", variant, "--compare", same)
        self.assertEqual(reverse.stdout, result.stdout)

    def test_empty_and_mismatched_expectations(self):
        empty = self.plugin("empty")
        with_skill = self.plugin("with skill", "open")
        self.assertEqual(self.run_check(empty, "--compare", with_skill, "--expect").returncode, 0)
        self.assertEqual(self.run_check(with_skill).returncode, 0)
        mismatch = self.run_check(with_skill, "--expect")
        self.assertEqual(mismatch.returncode, 1)
        self.assertIn("Unexpected: open", mismatch.stdout)
        self.assertIn("Missing: view", self.run_check(with_skill, "--expect", "view").stdout)

    def test_tree_includes_empty_directories_and_paths(self):
        left = self.plugin("one", "open")
        right = self.plugin("two", "open")
        (left / "skills/open/empty").mkdir()
        result = self.run_check(left, "--compare", right)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Distinct variants: open", result.stdout)
        self.assertIn("first: empty", result.stdout)

    def test_compares_symlink_targets_without_following(self):
        left = self.plugin("one", "open")
        right = self.plugin("two", "open")
        try:
            (left / "skills/open/link").symlink_to("missing-a")
            (right / "skills/open/link").symlink_to("missing-b")
        except OSError as error:
            self.skipTest(f"Symlinks unavailable: {error}")
        result = self.run_check(left, "--compare", right)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("first: link", result.stdout)

    @unittest.skipIf(os.name == "nt", "Windows checkouts synthesize POSIX execute bits")
    def test_compares_executable_modes(self):
        left = self.plugin("one", "open")
        right = self.plugin("two", "open")
        for root, mode in [(left, 0o644), (right, 0o755)]:
            helper = root / "skills/open/helper"
            helper.write_bytes(b"helper")
            helper.chmod(mode)
        self.assertIn("first: helper", self.run_check(left, "--compare", right).stdout)

    def test_missing_plugin_is_a_scan_error(self):
        result = self.run_check(self.base / "unknown", "--expect")
        self.assertEqual(result.returncode, 2)
        self.assertIn("Skill scan failed:", result.stderr)


if __name__ == "__main__":
    unittest.main()
