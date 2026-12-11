"""Offline checks for cross-platform channel generation and installer scope."""

import json
import tempfile
import tomllib
import unittest
from pathlib import Path

import generate_bundle as generator


def channel(name, command="list-items", **options):
    return {"name": name, "source": {"command": command}, **options}


def build(*channels, schema="stable-0.14"):
    spec = {"bundle": "catalog", "channelSchema": schema, "channels": list(channels)}
    return generator._build_bundle(spec, generator.PLATFORMS)


class GeneratorTests(unittest.TestCase):
    def test_documented_chain_renders_for_both_platforms(self):
        reference = Path(__file__).resolve().parents[1] / "references" / "bundle-spec.md"
        example = reference.read_text(encoding="utf-8").rsplit("```json", 1)[1].split("```")[0]
        bundle = generator._build_bundle(json.loads(example), generator.PLATFORMS)
        for platform, files in bundle["platforms"].items():
            self.assertEqual(len(files["channels"]), 3)
            project = tomllib.loads(files["channels"]["account-projects.toml"])
            variable = "$env:TV_ACCOUNT_ID" if platform == "windows" else "$TV_ACCOUNT_ID"
            self.assertIn(f'"{variable}"', project["source"]["command"])
            self.assertEqual(project["keybindings"]["enter"], "actions:next")
            self.assertNotIn("keybindings", tomllib.loads(files["channels"]["project-datasets.toml"]))

    def test_env_must_preserve_selection_in_a_value(self):
        for env in ({}, {"KEY": "constant"}, {"{}": "constant"}, {"KEY": ["{}"]}):
            with self.subTest(env=env), self.assertRaises(generator.SpecError):
                build(channel("start", enter=dict(to="end", command="tv end", env=env)), channel("end"))
        enter = dict(to="end", command="tv end", env={"KEY": "{split:\\t:0}"})
        bundle = build(channel("start", enter=enter), channel("end"))
        for files in bundle["platforms"].values():
            start = tomllib.loads(files["channels"]["start.toml"])
            self.assertIn("tv", start["metadata"]["requirements"])
            self.assertEqual(start["actions"]["next"]["env"], enter["env"])

    def test_invalid_commands_and_conflicting_settings_fail_early(self):
        for command in (True, 1, {}, " ", ["one", " "], ["one", 2], [dict(name="empty")]):
            with self.subTest(command=command), self.assertRaises(generator.SpecError):
                build(channel("demo", command), schema="current")
        for settings in (
            dict(source={"command": "one", "ansi": True, "display": "{}"}),
            dict(keybindings={"enter": "actions:missing"}),
            dict(watch=float("inf")),
        ):
            with self.subTest(settings=settings), self.assertRaises(generator.SpecError):
                build({**channel("demo"), **settings})
        named = [dict(name="count", run="count-items")]
        with self.assertRaises(generator.SpecError):
            build(channel("demo", named))
        self.assertTrue(build(channel("demo", named), schema="current"))

    def test_resolve_platform_before_matching_names(self):
        name = {"by_platform": {"macos": "mac-end", "windows": "win-end"}}
        command = {"by_platform": {"macos": "tv mac-end '{}'", "windows": "tv win-end '{}'"}}
        bundle = build(channel("start", enter=dict(to=name, command=command)), channel(name))
        for platform, files in bundle["platforms"].items():
            self.assertIn(f"{name['by_platform'][platform]}.toml", files["channels"])
        for names in (["List", "list"], ["NUL"], ["con.demo"], ["LPT1"]):
            with self.subTest(names=names), self.assertRaises(generator.SpecError):
                build(*(channel(value) for value in names))

    def test_regenerated_installers_ignore_stale_cables(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            generator._write_bundle(build(channel("old")), output)
            generator._write_bundle(build(channel("new-one"), channel("new-two")), output)
            for platform, name in (("windows", "install.ps1"), ("macos", "install.sh")):
                installer = (output / platform / name).read_text(encoding="utf-8")
                self.assertTrue((output / platform / "cable" / "old.toml").is_file())
                self.assertNotIn("*.toml", installer)
                self.assertNotIn("old.toml", installer)
                self.assertIn("new-one.toml", installer)
                self.assertIn("new-two.toml", installer)


if __name__ == "__main__":
    unittest.main()
