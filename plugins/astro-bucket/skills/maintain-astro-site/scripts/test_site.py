"""Offline regression tests for the installed Astro Bucket helper."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import importlib.util

spec = importlib.util.spec_from_file_location("site_tool", Path(__file__).with_name("site.py"))
site_tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(site_tool)


class SiteTests(unittest.TestCase):
    def test_configuration_plan_does_not_write(self):
        with patch.object(site_tool.subprocess, "run") as run, contextlib.redirect_stdout(io.StringIO()) as output:
            site_tool.main(["configure", "--repo", "example/demo", "--source", "github",
                            "--repositories", "withastro/astro,vitejs/vite", "--title", "Test projects"])
        run.assert_not_called()
        lines = output.getvalue().splitlines()
        self.assertIn("SITE_TITLE", lines[0])
        self.assertIn("SITE_REPOSITORIES", lines[1])
        self.assertIn("SITE_SOURCE", lines[2])

    def test_limits_targets_and_sources(self):
        for args in (
            ["refresh", "--repo", "https://github.com/owner/name"],
            ["rollback", "--repo", "a/b", "--release", "../test"],
            ["configure", "--repo", "a/b", "--source", "github", "--repositories", "a/b,A/b"],
            ["configure", "--repo", "a/b", "--source", "github", "--repositories", "a/b", "--table", "a.b"],
            ["configure", "--repo", "a/b", "--source", "bigquery", "--project", "a-project", "--table", "d.t WHERE true"],
            ["configure", "--repo", "a/b", "--source", "bigquery"],
        ):
            with self.subTest(args=args), self.assertRaises(ValueError):
                site_tool.commands(site_tool.parse(args))

    def test_query_and_activity_commands(self):
        config = site_tool.parse(["configure", "--repo", "a/b", "--source", "bigquery",
                                  "--project", "a-project", "--table", "data.sites"])
        self.assertEqual(site_tool.settings(config), {
            "BIGQUERY_PROJECT": "a-project", "BIGQUERY_TABLE": "data.sites",
            "BIGQUERY_LOCATION": "US", "SITE_SOURCE": "bigquery",
        })
        for action, value in (("pause", "false"), ("resume", "true")):
            command, = site_tool.commands(site_tool.parse([action, "--repo", "a/b"]))
            self.assertEqual(command[-1], value)
        status = site_tool.commands(site_tool.parse(["status", "--repo", "a/b"]))
        self.assertEqual(status[0][-1], "name")
        self.assertIn("refresh.yml", status[1])

    def test_apply_dispatches_main_only(self):
        with patch.object(site_tool.subprocess, "run") as run, contextlib.redirect_stdout(io.StringIO()):
            site_tool.main(["rollback", "--repo", "a/b", "--release", "run-42-1", "--apply"])
        self.assertEqual(run.call_args.args[0], ["gh", "workflow", "run", "refresh.yml",
                         "--repo", "a/b", "--ref", "main", "-f", "rollback=run-42-1"])
        self.assertTrue(run.call_args.kwargs["check"])

    def test_new_site_uses_allowlist_and_rejects_existing_targets(self):
        with tempfile.TemporaryDirectory() as base:
            source = Path(base) / "starter"
            output = Path(base) / "new-site"
            for path in site_tool.STARTER:
                target = source / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("", encoding="utf8")
            (source / ".env").write_text("EXAMPLE=1")
            (source / "package.json").write_text(json.dumps({"name": "starter", "scripts": {
                "build": "build", "verify": "verify", "validate": "validate"}}))
            (source / "package-lock.json").write_text('{"name":"starter","packages":{"":{}}}')
            (source / site_tool.WORKFLOW).write_text(
                "PUBLISH_ENABLED workflow_dispatch: id-token: write scripts/publish.mjs")
            with patch.object(site_tool.subprocess, "run") as run:
                result = site_tool.initialize(source, output)
                self.assertEqual(run.call_args.args[0], ["git", "init", "-b", "main"])
                for invalid in (output, source / "nested"):
                    with self.assertRaises(ValueError):
                        site_tool.initialize(source, invalid)
            self.assertEqual(result["name"], "new-site")
            self.assertFalse((output / ".env").exists())
            self.assertEqual(json.loads((output / "package-lock.json").read_text())["packages"][""]["name"], "new-site")
