"""Single-request Gemini image and speech generation through Vertex AI v1."""

import base64
import io
import json
import os
import re
import wave


HOSTS = {
    "global": "aiplatform.googleapis.com",
    "us": "aiplatform.us.rep.googleapis.com",
    "eu": "aiplatform.eu.rep.googleapis.com",
}
IMAGE_MODELS = ("gemini-3.1-flash-image", "gemini-nano-banana-2.1", "gemini-nano-banana-3")
SPEECH_MODELS = ("gemini-3.8-flash-lite-tts", "gemini-3.8-flash-tts")
MAX_RESPONSE_BYTES = 96 * 1024 * 1024
RATIOS = "1:1 3:2 2:3 3:4 4:3 4:5 5:4 9:16 16:9 21:9 1:4 4:1 1:8 8:1".split()
VOICES = (
    "Achernar Achird Algenib Algieba Alnilam Aoede Autonoe Callirrhoe Charon Despina "
    "Enceladus Erinome Fenrir Gacrux Iapetus Kore Laomedeia Leda Orus Puck Pulcherrima "
    "Rasalgethi Sadachbia Sadaltager Schedar Sulafat Umbriel Vindemiatrix Zephyr Zubenelgenubi"
).split()


def add_arguments(image, speech):
    for parser, models in ((image, IMAGE_MODELS), (speech, SPEECH_MODELS)):
        parser.add_argument("--project", default=os.getenv("GOOGLE_CLOUD_PROJECT"),
                            help="Google Cloud project ID or number (default GOOGLE_CLOUD_PROJECT)")
        parser.add_argument("--location", choices=HOSTS, default=os.getenv("GOOGLE_CLOUD_LOCATION", "global"),
                            help="Vertex AI location (default GOOGLE_CLOUD_LOCATION or global)")
        parser.add_argument("--model", choices=models, default=models[0], help="Default %(default)s")
    image.add_argument("--aspect-ratio", choices=RATIOS, default="1:1", help="Default %(default)s")
    image.add_argument("--image-size", choices=("1K", "2K", "4K"), default="1K", help="Default %(default)s")
    image.add_argument("--background", choices=("auto", "opaque", "transparent"),
                       help="Nano Banana 3 only. Transparency requires a PNG output.")
    speech.add_argument("--voice", choices=VOICES, default="Kore", help="Prebuilt voice (default %(default)s)")
    speech.add_argument("--instructions", help="Delivery style, accent and pacing, separate from the transcript")
    speech.add_argument("--sample-rate", type=int, choices=(24000, 48000), default=24000,
                         help="Mono WAV sample rate in Hz (default %(default)s)")


def _build_request(args):
    if not args.prompt.strip():
        raise ValueError("Supply a nonempty prompt or speech script.")
    if not args.project and not args.dry_run:
        raise ValueError("Set GOOGLE_CLOUD_PROJECT or pass --project before generating media.")
    if args.project and not re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]|[0-9]+", args.project):
        raise ValueError("Use a Google Cloud project ID or project number for --project.")
    # argparse skips choices validation for environment-derived defaults.
    if args.location not in HOSTS:
        raise ValueError("Use --location global, us or eu for these Gemini models.")
    if args.model.startswith("gemini-nano-banana-") and args.location != "global":
        raise ValueError(f"{args.model} requires --location global. For us or eu use gemini-3.1-flash-image.")

    meta = {"project": args.project, "location": args.location, "model": args.model}
    part = {"text": args.prompt}
    suffix = args.output.suffix.lower()
    if args.kind == "image":
        image_format = {".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg"}.get(suffix)
        if not image_format:
            raise ValueError("Choose a .png, .jpg or .jpeg image output.")
        if args.background and args.model != "gemini-nano-banana-3":
            raise ValueError("Use --model gemini-nano-banana-3 for --background.")
        if args.background == "transparent" and image_format != "png":
            raise ValueError("For transparency, choose a .png output.")
        meta.update(format=image_format, aspect_ratio=args.aspect_ratio, image_size=args.image_size)
        config = {
            "responseModalities": ["TEXT", "IMAGE"],
            "imageConfig": {
                "aspectRatio": args.aspect_ratio,
                "imageSize": args.image_size,
                "imageOutputOptions": {"mimeType": f"image/{image_format}"},
            },
        }
        if args.background:
            config["imageConfig"]["background"] = args.background.upper()
            meta["background"] = args.background
    else:
        if suffix != ".wav":
            raise ValueError("Choose a .wav speech output.")
        if args.instructions:
            part["speechMetadata"] = {"style": args.instructions}
        meta.update(format="wav", voice=args.voice, sample_rate=args.sample_rate)
        # Unary synthesis already wraps the PCM samples in a WAV container.
        config = {
            "responseModalities": ["AUDIO"],
            "speechConfig": {"voiceConfig": {"voice": args.voice}},
            "responseFormat": [{"audio": {"mimeType": "AUDIO_WAV", "sampleRate": args.sample_rate}}],
        }
    return {"contents": [{"role": "user", "parts": [part]}], "generationConfig": config}, meta


def _post(url, body):
    try:
        import google.auth
        from google.auth.transport.requests import AuthorizedSession
    except ImportError:
        raise RuntimeError(
            'Install Vertex dependencies with python -m pip install "google-auth[requests]>=2.30,<3".'
        ) from None

    try:
        credentials, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
        with AuthorizedSession(credentials, max_refresh_attempts=0) as session:
            with session.post(url, json=body, timeout=(10, 180), allow_redirects=False, stream=True) as response:
                return _read_response(response)
    except google.auth.exceptions.GoogleAuthError:
        raise RuntimeError(
            "Check Application Default Credentials. For local use run gcloud auth application-default login."
        ) from None
    except (OSError, ValueError):
        raise RuntimeError("Vertex AI connection failed. Check connectivity and request status before retrying.") from None


def _read_response(response):
    if response.status_code != 200:
        hint = {
            400: "Check the input, model, voice and generation options.",
            401: "Refresh Application Default Credentials.",
            403: "Check the Vertex AI API, billing and prediction permissions in the chosen project.",
            404: "Check project, model and location availability.",
            429: "Check quota and capacity before retrying.",
        }.get(response.status_code, "Check the request status before retrying.")
        raise RuntimeError(f"Vertex AI returned HTTP {response.status_code}. {hint}")
    raw = bytearray()
    for chunk in response.iter_content(64 * 1024):
        if len(raw) + len(chunk) > MAX_RESPONSE_BYTES:
            raise RuntimeError("Vertex AI response exceeded 96 MiB. Try a smaller image or shorter script.")
        raw.extend(chunk)
    try:
        return json.loads(raw)
    except (ValueError, RecursionError):
        raise RuntimeError("Vertex AI returned invalid JSON.") from None


def _media(response, meta):
    try:
        if response.get("promptFeedback", {}).get("blockReason"):
            raise RuntimeError("Vertex AI blocked the request. Review the prompt.")
        candidate = response["candidates"][0]
        if candidate.get("finishReason") != "STOP":
            raise RuntimeError("Vertex AI did not finish generation. Check content restrictions and input length.")
        parts = candidate["content"]["parts"]
        blobs = [part["inlineData"] for part in parts if not part.get("thought") and "inlineData" in part]
        if len(blobs) != 1:
            raise RuntimeError("Expected one media item from Vertex AI. Request a single image or narration.")
        mime = blobs[0]["mimeType"].lower()
        data = base64.b64decode(blobs[0]["data"], validate=True)
    except (KeyError, IndexError, AttributeError, TypeError, ValueError):
        raise RuntimeError("Vertex AI returned missing or malformed media.") from None

    if meta["format"] == "wav":
        try:
            with wave.open(io.BytesIO(data), "rb") as audio:
                frames = audio.getnframes()
                valid = (mime == "audio/wav" and audio.getnchannels() == 1 and audio.getsampwidth() == 2
                         and audio.getframerate() == meta["sample_rate"] and frames > 0
                         and len(audio.readframes(frames)) == 2 * frames)
        except (EOFError, RuntimeError, wave.Error):
            valid = False
    elif meta["format"] == "png":
        valid = (mime == "image/png" and data.startswith(b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR")
                 and data.endswith(b"\0\0\0\0IEND\xaeB\x60\x82"))
        # Nano Banana 3 promises an RGBA PNG (IHDR color type 6) for TRANSPARENT.
        if valid and meta.get("background") == "transparent" and data[25] != 6:
            raise RuntimeError("Vertex AI returned a PNG without the requested RGBA channels.")
    else:
        valid = (mime == "image/jpeg" and len(data) > 12
                 and data.startswith(b"\xff\xd8\xff") and data.endswith(b"\xff\xd9"))
    if not valid:
        raise RuntimeError("Vertex AI returned incomplete media or an unexpected output format.")
    return data


def generate(args) -> tuple[bytes | None, dict]:
    body, meta = _build_request(args)
    if args.dry_run:
        return None, meta
    url = (f"https://{HOSTS[args.location]}/v1/projects/{args.project}/locations/{args.location}"
           f"/publishers/google/models/{args.model}:generateContent")
    return _media(_post(url, body), meta), meta
