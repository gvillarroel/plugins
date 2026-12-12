"""Exercise request and response contracts without calling OpenAI."""

import argparse
import base64
import io
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch
import wave

import openai_media as media


PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUB"
    "AScY42YAAAAASUVORK5CYII="
)


def speech_response(data, finish="stop", refusal=None):
    message = {"audio": {"data": base64.b64encode(data).decode()}, "refusal": refusal}
    return {"choices": [{"finish_reason": finish, "message": message}]}


class OpenAIMediaTests(unittest.TestCase):
    def setUp(self):
        self.parser = argparse.ArgumentParser()
        commands = self.parser.add_subparsers(dest="kind")
        media.add_arguments(commands.add_parser("image"), commands.add_parser("speech"))
        self.enterContext(patch.dict(os.environ, {"OPENAI_API_KEY": "test-key"}))
        self.https = self.enterContext(patch.object(media.http.client, "HTTPSConnection"))
        self.conn = self.https.return_value
        self.response = self.conn.getresponse.return_value
        self.response.status = 200

    def args(self, command, output, *options):
        args = self.parser.parse_args([command, *options])
        args.output = Path(output)
        args.prompt = "¿Cuándo llegas?"
        args.dry_run = False
        return args

    def request(self):
        self.https.assert_called_once_with("api.openai.com", timeout=180)
        self.conn.request.assert_called_once()
        self.conn.close.assert_called_once()
        call = self.conn.request.call_args
        self.assertEqual(call.args[0], "POST")
        self.assertEqual(call.kwargs["headers"]["Authorization"], "Bearer test-key")
        return call.args[1], json.loads(call.kwargs["body"])

    def test_dry_run_validates_without_credentials_network_or_private_text(self):
        del os.environ["OPENAI_API_KEY"]
        for args in (
            self.args("image", "poster.PNG"),
            self.args("speech", "script.wav", "--instructions", "confidential"),
        ):
            args.dry_run = True
            data, metadata = media.generate(args)
            self.assertIsNone(data)
            self.assertNotIn(args.prompt, str(metadata))
            self.assertNotIn("confidential", str(metadata))
            self.assertEqual(metadata["model"], args.model)
        self.https.assert_not_called()

    def test_preflight_errors(self):
        for args in (
            self.args("image", "poster.jpg", "--background", "transparent"),
            self.args("image", "poster.png", "--model", "gpt-image-2.5-flare", "--complexity", "low"),
            self.args("image", "poster.gif"),
            self.args("speech", "wrong.png"),
            *(self.args("image", "poster.png", "--size", size) for size in
              ("bad", "512x512", "1024x1025", "3840x3840", "4000x1920", "2048x512")),
        ):
            with self.subTest(args=args), self.assertRaises(ValueError):
                args.dry_run = True
                media.generate(args)
        args = self.args("image", "poster.png")
        for prompt in (" ", "x" * 32_001):
            args.prompt = prompt
            with self.assertRaises(ValueError):
                media.generate(args)
        self.https.assert_not_called()

    def test_image_payload_and_decoding(self):
        self.response.read.return_value = json.dumps({"data": [{"b64_json": base64.b64encode(PNG).decode()}]}).encode()
        args = self.args("image", "poster.png", "--size", "1536x864", "--quality", "high",
                         "--background", "transparent", "--model", "gpt-image-2.6-sunburst")
        data, metadata = media.generate(args)
        self.assertEqual(data, PNG)
        self.assertEqual(metadata["format"], "png")
        path, payload = self.request()
        self.assertEqual(path, "/v1/images/generations")
        self.assertEqual(payload, {"model": args.model, "prompt": args.prompt, "output_format": "png",
                                   "size": "1536x864", "quality": "high", "background": "transparent"})

    def test_complexity_is_independent_of_render_quality(self):
        for model, quality, complexity in (
            ("gpt-image-2.6-flare", "xhigh", "low"),
            ("gpt-image-2.6-sunburst", "max", "medium"),
            ("gpt-image-2.5-sunburst", "xhigh", None),
        ):
            options = ["--model", model, "--quality", quality]
            if complexity:
                options.extend(["--complexity", complexity])
            args = self.args("image", "lake.png", *options)
            _, payload, settings = media._image_request(args, "png")
            with self.subTest(model=model):
                self.assertEqual(payload["quality"], quality)
                self.assertEqual(settings["quality"], quality)
                if complexity:
                    self.assertEqual(payload["complexity"], complexity)
                    self.assertEqual(settings["complexity"], complexity)
                else:
                    self.assertNotIn("complexity", payload)

    def test_speech_separates_script_from_direction(self):
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as wav:
            wav.setparams((1, 2, 24000, 0, "NONE", ""))
            wav.writeframes(b"\x00\x00" * 50)
        self.response.read.return_value = json.dumps(speech_response(buffer.getvalue())).encode()
        args = self.args("speech", "voice.WAV", "--voice", "cedar", "--instructions", "Speak slowly.")
        data, metadata = media.generate(args)
        self.assertEqual(data, buffer.getvalue())
        self.assertEqual(metadata, {"model": "gpt-audio-1.5", "voice": "cedar", "format": "wav"})
        path, payload = self.request()
        self.assertEqual(path, "/v1/chat/completions")
        self.assertEqual(payload["modalities"], ["text", "audio"])
        self.assertEqual(payload["audio"], {"voice": "cedar", "format": "wav"})
        direction, script = payload["messages"]
        self.assertEqual(script, {"role": "user", "content": args.prompt})
        self.assertIn(args.instructions, direction["content"])
        self.assertIn("verbatim", direction["content"])

    def test_file_signatures(self):
        for fmt, sample in (
            ("jpeg", b"\xff\xd8\xff" + bytes(30) + b"\xff\xd9"),
            ("webp", b"RIFF\x22\x00\x00\x00WEBP" + bytes(30)),
            ("mp3", b"ID3" + bytes(30)), ("mp3", b"\xff\xfb\x90\x44" + bytes(30)),
            ("flac", b"fLaC" + bytes(30)),
        ):
            with self.subTest(fmt=fmt):
                self.assertTrue(media._matches_format(sample, fmt))
                self.assertFalse(media._matches_format(PNG, fmt))
                if fmt in ("jpeg", "webp"):
                    self.assertFalse(media._matches_format(sample[:-1], fmt))
        self.assertFalse(media._matches_format(PNG[:-1], "png"))

    def test_reject_missing_corrupt_refused_and_truncated_results(self):
        for kind, name, result in (
            ("image", "x.png", {"data": []}),
            ("image", "x.png", {"data": [{"b64_json": "@invalid"}]}),
            ("speech", "x.wav", speech_response(PNG)),
            ("speech", "x.mp3", speech_response(b"ID3" + bytes(40), "length")),
            ("speech", "x.mp3", speech_response(b"ID3" + bytes(40), refusal="private")),
            ("speech", "x.wav", {"choices": [{"finish_reason": "stop", "message": None}]}),
        ):
            self.response.read.return_value = json.dumps(result).encode()
            with self.subTest(kind=kind), self.assertRaises(RuntimeError) as error:
                media.generate(self.args(kind, name))
            self.assertNotIn("private", str(error.exception))

    def test_credentials_are_local_only(self):
        for key in ("", "invalid\nkey"):
            os.environ["OPENAI_API_KEY"] = key
            with self.assertRaisesRegex(RuntimeError, "OPENAI_API_KEY"):
                media.generate(self.args("speech", "voice.mp3"))
        self.https.assert_not_called()

    def test_does_not_follow_redirects_or_replay_failures(self):
        for status in (302, 401, 429, 500):
            self.conn.reset_mock()
            self.response.status = status
            with self.assertRaisesRegex(RuntimeError, f"HTTP {status}"):
                media.generate(self.args("image", "poster.png"))
            self.conn.request.assert_called_once()
            self.conn.close.assert_called_once()
            self.response.read.assert_not_called()

    def test_sanitized_transport_and_decoding_errors(self):
        self.response.read.return_value = b"test-key"
        for error in (None, TimeoutError("test-key")):
            self.response.read.side_effect = error
            with self.assertRaises(RuntimeError) as caught:
                media.generate(self.args("image", "poster.png"))
            self.assertNotIn("test-key", str(caught.exception))
        self.response.read.side_effect = None
        with patch.object(media, "MAX_RESPONSE_BYTES", 1), self.assertRaisesRegex(RuntimeError, "exceeded"):
            media.generate(self.args("image", "poster.png"))


if __name__ == "__main__":
    unittest.main()
