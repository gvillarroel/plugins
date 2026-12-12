---
name: generate-vertex-ai-media
description: Generate still images and spoken narration with Gemini on Google Cloud Vertex AI. Use for Vertex AI, Gemini TTS or Nano Banana requests in a Google Cloud project, including Spanish voiceovers, WAV at 24 or 48 kHz, PNG and JPEG. Preview settings offline or save an actual file. For requests that name OpenAI, use the OpenAI plugin.
---

# Generate media with Vertex AI

Use [generate.py](scripts/generate.py) with Python 3.11 or later. Resolve it
relative to this skill and keep the working directory in the user's project.
Each run creates one new file through the Vertex AI `generateContent` API.

## Choose the output

For the newest image model, select `--model gemini-nano-banana-3` when
`global` is allowed. Use `gemini-3.1-flash-image` for `us` or `eu`. For current
models, locations or API changes, check the [dated API reference](references/api.md)
and recheck its official sources.

| Request | Defaults | Controls |
| --- | --- | --- |
| `image` from a description | `gemini-3.1-flash-image`, square, 1K | `--aspect-ratio`, `--image-size` (1K, 2K, 4K), `--background` (Nano Banana 3 only). Save PNG or JPEG. |
| `speech` from a script | `gemini-3.8-flash-lite-tts`, voice `Kore` | `--voice`, `--instructions`, `--sample-rate` (24000 or 48000). Save mono 16-bit WAV. |

Describe subject, lighting and framing for images. Choose 16:9 for a slide or
9:16 for a vertical cover. Preserve the spoken script and its language. Put
style, pace and accent in `--instructions`. Use 48 kHz when the destination
video project requires it. This workflow covers new images and spoken audio.

## Preview offline

Run these examples from the skill directory or use an absolute script path.
Choose an existing destination directory. The extension sets the file format.

```sh
python scripts/generate.py image --prompt "Mountain lake at sunrise, watercolor, no lettering" --aspect-ratio 16:9 --image-size 2K --output lake.png --dry-run
python scripts/generate.py image --model gemini-nano-banana-3 --location global --prompt "A folded paper crane, isolated" --background transparent --output crane.png --dry-run
python scripts/generate.py speech --text "Hoy viajamos al sur de Chile." --voice Kore --instructions "Warm Chilean Spanish, measured pace" --sample-rate 48000 --output tour.wav --dry-run
```

Use `--input script.txt` or `--input -` for a UTF-8 file or stdin in place of
`--text` or `--prompt`. Prefer these for private or multiline content.
Use `image --help` or `speech --help` to list models and options. A dry run
needs no credentials or dependencies and writes no media.

## Generate in the selected project

1. Choose `--project` or `GOOGLE_CLOUD_PROJECT`. Use `--location` or
   `GOOGLE_CLOUD_LOCATION` (`global` by default, also `us` and `eu` for the
   default models). Honor location constraints. Check the project has billing,
   the Vertex AI API and permission to use the selected model.
2. Use [Application Default Credentials](https://cloud.google.com/docs/authentication/provide-credentials-adc).
   For local development the user can run `gcloud auth application-default login`.
   On Google Cloud prefer an attached service account. Keep tokens and credential
   files out of prompts, arguments and reports.
3. Omit `--dry-run` for one billable request. Use `uv run --script` in place of
   `python` to resolve dependencies, or install `python -m pip install "google-auth[requests]>=2.30,<3"`
   in the active environment. The prompt or script and style instructions go to Google Cloud.
4. Read the JSON result and verify the file. Inspect image framing or listen to
   the voiceover when possible. Return the path, identify synthetic speech and
   report any checks still needed. For a preview report only the settings.

On a timeout, check project usage before retrying. Keep the selected provider
and location. A dry run cannot confirm project access or service availability.
