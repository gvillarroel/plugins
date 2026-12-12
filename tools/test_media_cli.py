"""Exercise both independently packaged media commands without API access."""

from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import runpy
import shlex
import sys
import tempfile
import unittest
from unittest.mock import patch


PLUGINS = Path(__file__).resolve().parents[1] / "plugins"


def load_command(name):
    folder = PLUGINS / name / "skills" / f"generate-{name}" / "scripts"
    with patch.object(sys, "path", [str(folder), *sys.path]):
        return runpy.run_path(str(folder / "generate.py"))


class MediaCommands(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.commands = {name: load_command(name) for name in ("openai-media", "vertex-ai-media")}

    def test_published_model_references_and_examples(self):
        for name, command in self.commands.items():
            provider = command["provider"]
            folder = Path(provider.__file__).parents[1]
            guide = (folder / "SKILL.md").read_text(encoding="utf-8")
            reference = (folder / "references/api.md").read_text(encoding="utf-8")
            self.assertIn("(references/api.md)", guide)
            for model in (*provider.IMAGE_MODELS, *provider.SPEECH_MODELS):
                self.assertIn(f"`{model}`", reference)
            seen = set()
            with patch.object(provider, "_post") as post:
                for line in guide.splitlines():
                    if not line.startswith("python scripts/generate.py "):
                        continue
                    with self.subTest(name=name, example=line):
                        args = command["parse_args"](shlex.split(line)[2:])
                        self.assertTrue(args.dry_run)
                        args.output = self.root / args.output.name
                        result = command["run"](args)
                        self.assertEqual(result["model"], args.model)
                        seen.add(result["kind"])
                        self.assertFalse(args.output.exists())
                self.assertEqual(seen, {"image", "speech"})
                post.assert_not_called()

    def test_utf8_preview_is_private_and_creates_no_files(self):
        source = self.root / "script.txt"
        source.write_text("¡Hola!\nDía dos.", encoding="utf-8-sig")
        for name, command in self.commands.items():
            output = self.root / "sample.wav"
            with self.subTest(name=name), patch.object(command["provider"], "_post") as post:
                log = StringIO()
                with redirect_stdout(log):
                    command["main"](["speech", "--input", str(source), "--output", str(output),
                                     "--instructions", "softly", "--dry-run"])
                result = json.loads(log.getvalue())
                self.assertTrue(result["dry_run"])
                self.assertEqual(result["format"], "wav")
                self.assertNotIn("Hola", log.getvalue())
                self.assertNotIn("softly", log.getvalue())
                post.assert_not_called()
                self.assertFalse(output.exists())

    def test_write_once_and_reject_existing_output_before_generation(self):
        for name, command in self.commands.items():
            output = self.root / f"{name}.png"
            args = command["parse_args"](["image", "--prompt", "a lake", "--output", str(output)])
            with self.subTest(name=name), patch.object(command["provider"], "generate") as generate:
                generate.return_value = (b"fixture", {"format": "png"})
                result = command["run"](args)
                self.assertEqual(result["bytes"], 7)
                self.assertFalse(result["dry_run"])
                with self.assertRaisesRegex(ValueError, "already exists"):
                    command["run"](args)
                generate.assert_called_once()
                self.assertEqual(output.read_bytes(), b"fixture")

    def test_concurrent_writer_keeps_its_file(self):
        for name, command in self.commands.items():
            output = self.root / f"{name}.png"
            args = command["parse_args"](["image", "--prompt", "a lake", "--output", str(output)])

            def race(request):
                request.output.write_bytes(b"other file")
                return b"new image", {"format": "png"}

            with self.subTest(name=name), patch.object(command["provider"], "generate", race):
                with self.assertRaises(FileExistsError):
                    command["run"](args)
                self.assertEqual(output.read_bytes(), b"other file")


if __name__ == "__main__":
    unittest.main()
