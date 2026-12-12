"""Offline Vertex AI request, transport and payload contracts."""

import argparse
import base64
import io
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch
import wave

import vertex_media as vertex


PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUB"
    "AScY42YAAAAASUVORK5CYII="
)


def wav(rate=24000):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as output:
        output.setparams((1, 2, rate, 0, "NONE", ""))
        output.writeframes(b"\x01\x00\x00\x00")
    return buffer.getvalue()


def result(mime, data):
    blob = {"mimeType": mime, "data": base64.b64encode(data).decode("ascii")}
    parts = [{"thought": True, "inlineData": {}}, {"text": "unused"}, {"inlineData": blob}]
    return {"candidates": [{"finishReason": "STOP", "content": {"parts": parts}}]}


def args(kind, output, *options, dry_run=False):
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="kind")
    vertex.add_arguments(commands.add_parser("image"), commands.add_parser("speech"))
    parsed = parser.parse_args([kind, *options])
    parsed.output = Path(output)
    parsed.prompt = "Privado, ¡canción!"
    parsed.dry_run = dry_run
    return parsed


class VertexMediaTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {
            "GOOGLE_CLOUD_PROJECT": "sample-project", "GOOGLE_CLOUD_LOCATION": "global"
        }))
        self.post = self.enterContext(patch.object(vertex, "_post"))

    def test_dry_run_uses_no_auth_and_omits_sensitive_input(self):
        del os.environ["GOOGLE_CLOUD_PROJECT"]
        audio = args("speech", "clip.wav", "--instructions", "private style", dry_run=True)
        data, meta = vertex.generate(audio)
        self.assertIsNone(data)
        self.assertEqual(meta, {"format": "wav", "sample_rate": 24000, "voice": "Kore",
                                "model": "gemini-3.8-flash-lite-tts", "location": "global", "project": None})
        audio.dry_run = False
        with self.assertRaisesRegex(ValueError, "GOOGLE_CLOUD_PROJECT"):
            vertex.generate(audio)
        self.post.assert_not_called()

    def test_invalid_options_never_contact_google(self):
        invalid = [
            args("image", "photo.gif"),
            args("speech", "speech.mp3"),
            args("speech", "clip.wav", "--project", "../other"),
            args("image", "photo.jpg", "--model", "gemini-nano-banana-2.1", "--location", "us"),
            args("image", "photo.png", "--model", "gemini-nano-banana-3", "--location", "eu"),
            args("image", "photo.png", "--background", "transparent"),
            args("image", "photo.jpg", "--model", "gemini-nano-banana-3", "--background", "transparent"),
        ]
        os.environ["GOOGLE_CLOUD_LOCATION"] = "us.example.net"
        invalid.append(args("image", "photo.jpg"))
        for request in invalid:
            with self.subTest(request=request), self.assertRaises(ValueError):
                vertex.generate(request)
        self.post.assert_not_called()

    def test_nano_banana_3_transparency(self):
        rgba = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIW2NgYGBgAAAABQABh6FO1AAAAABJRU5ErkJggg=="
        )
        request = args("image", "crane.png", "--model", "gemini-nano-banana-3",
                       "--background", "transparent", "--image-size", "2K")
        self.post.return_value = result("image/png", rgba)
        data, meta = vertex.generate(request)
        self.assertEqual(data, rgba)
        self.assertEqual(meta["background"], "transparent")
        url, payload = self.post.call_args.args
        self.assertTrue(url.endswith("/locations/global/publishers/google/models/gemini-nano-banana-3:generateContent"))
        self.assertEqual(payload["generationConfig"]["imageConfig"], {
            "imageSize": "2K", "aspectRatio": "1:1", "background": "TRANSPARENT",
            "imageOutputOptions": {"mimeType": "image/png"},
        })
        self.post.return_value = result("image/png", PNG)
        with self.assertRaisesRegex(RuntimeError, "RGBA"):
            vertex.generate(request)

    def test_native_png_with_mixed_text_and_thoughts(self):
        self.post.return_value = result("image/png", PNG)
        data, meta = vertex.generate(args("image", "photo.PNG", "--aspect-ratio", "16:9", "--image-size", "2K"))
        self.assertEqual(data, PNG)
        self.assertEqual(meta["format"], "png")
        self.assertEqual(meta["project"], "sample-project")
        url, payload = self.post.call_args.args
        self.assertEqual(url, "https://aiplatform.googleapis.com/v1/projects/sample-project/locations/global/"
                              "publishers/google/models/gemini-3.1-flash-image:generateContent")
        self.assertEqual(payload["generationConfig"], {
            "responseModalities": ["TEXT", "IMAGE"],
            "imageConfig": {"aspectRatio": "16:9", "imageSize": "2K", "imageOutputOptions": {"mimeType": "image/png"}},
        })

    def test_native_wav_and_separate_speech_directions(self):
        self.post.return_value = result("audio/wav", wav(48000))
        for location in ("us", "eu"):
            request = args("speech", "voice.wav", "--location", location, "--project", "my-project",
                           "--voice", "Sulafat", "--instructions", "Calm", "--sample-rate", "48000")
            data, meta = vertex.generate(request)
            self.assertEqual(data, wav(48000))
            self.assertEqual(meta["sample_rate"], 48000)
            url, payload = self.post.call_args.args
            self.assertEqual(url, f"https://aiplatform.{location}.rep.googleapis.com/v1/projects/my-project/"
                                  f"locations/{location}/publishers/google/models/gemini-3.8-flash-lite-tts:generateContent")
            self.assertEqual(payload["contents"][0]["parts"], [
                {"text": request.prompt, "speechMetadata": {"style": "Calm"}}
            ])
            self.assertEqual(payload["generationConfig"], {
                "responseModalities": ["AUDIO"],
                "responseFormat": [{"audio": {"mimeType": "AUDIO_WAV", "sampleRate": 48000}}],
                "speechConfig": {"voiceConfig": {"voice": "Sulafat"}},
            })

    def test_rejects_invalid_media_wrong_format_truncated_and_filtered_responses(self):
        blocked = result("image/png", PNG)
        blocked["candidates"][0]["finishReason"] = "SAFETY"
        invalid_encoding = result("image/png", PNG)
        invalid_encoding["candidates"][0]["content"]["parts"][-1]["inlineData"]["data"] += "$"
        for response in (
            None, {}, blocked, {"promptFeedback": {"blockReason": "SAFETY"}}, invalid_encoding,
            result("image/jpeg", PNG), result("image/png", PNG[:-4]), result("image/png", b"<error>"),
            {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": "No image"}]}}]},
        ):
            with self.subTest(response=response), self.assertRaises(RuntimeError):
                self.post.return_value = response
                vertex.generate(args("image", "out.png"))
        for data in (wav(48000), wav()[:-1], b"bad"):
            with self.subTest(data=data), self.assertRaises(RuntimeError):
                self.post.return_value = result("audio/wav", data)
                vertex.generate(args("speech", "clip.wav"))


class TransportTests(unittest.TestCase):
    def test_adc_single_request_no_redirects_or_sensitive_errors(self):
        google = MagicMock()
        transport = google.auth.transport.requests
        session = transport.AuthorizedSession.return_value.__enter__.return_value
        google.auth.default.return_value = ("fake-credentials", "sample-project")
        google.auth.exceptions.GoogleAuthError = PermissionError
        with patch.dict(sys.modules, {"google": google, "google.auth": google.auth,
                                      "google.auth.transport": google.auth.transport,
                                      "google.auth.transport.requests": transport}):
            response = session.post.return_value.__enter__.return_value
            response.status_code = 403
            response.text = "secret"
            with self.assertRaisesRegex(RuntimeError, "403") as error:
                vertex._post("url", {"text": "secret"})
            self.assertNotIn("secret", str(error.exception))
            transport.AuthorizedSession.assert_called_once_with("fake-credentials", max_refresh_attempts=0)
            session.post.assert_called_once_with(
                "url", json={"text": "secret"}, timeout=(10, 180), allow_redirects=False, stream=True
            )
            response.iter_content.assert_not_called()
            response.status_code = 200
            response.iter_content.return_value = [b'{"ok"', b': true}']
            self.assertEqual(vertex._post("url", {}), {"ok": True})
            with patch.object(vertex, "MAX_RESPONSE_BYTES", 8), self.assertRaisesRegex(RuntimeError, "exceeded"):
                vertex._post("url", {})
            response.iter_content.return_value = [b"invalid JSON"]
            with self.assertRaisesRegex(RuntimeError, "invalid JSON"):
                vertex._post("url", {})
            google.auth.default.side_effect = PermissionError("secret")
            with self.assertRaisesRegex(RuntimeError, "Application Default Credentials") as error:
                vertex._post("url", {})
            self.assertNotIn("secret", str(error.exception))


if __name__ == "__main__":
    unittest.main()
