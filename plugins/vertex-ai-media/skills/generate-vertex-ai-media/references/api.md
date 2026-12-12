# Vertex AI media API reference

Reviewed against official Google Cloud documentation on **2026-12-12**.
For a request about the latest API, check the [release notes](https://docs.cloud.google.com/gemini-enterprise-agent-platform/release-notes)
and [model lifecycle](https://docs.cloud.google.com/gemini/platform/models/model-versions)
first. Verify the required location on the model page. If offline, give the
review date and explain that availability has not been rechecked.

## Select a model

| Task | Model ID and official reference | Locations for this command |
| --- | --- | --- |
| Latest image model, including transparent cutouts | [`gemini-nano-banana-3`](https://docs.cloud.google.com/gemini/platform/models/gemini/nano-banana-3) | `global` |
| Reproduce a Nano Banana 2.1 workflow | [`gemini-nano-banana-2.1`](https://docs.cloud.google.com/gemini/platform/models/gemini/nano-banana-2-1) | `global` |
| General images and regional processing (CLI default) | [`gemini-3.1-flash-image`](https://docs.cloud.google.com/gemini/platform/models/gemini/3-1-flash-image) | `global`, `us`, `eu` |
| Everyday narration (CLI default) | [`gemini-3.8-flash-lite-tts`](https://docs.cloud.google.com/gemini/platform/models/gemini/3-8-flash-lite-tts) | `global`, `us`, `eu` |
| Expressive delivery or detailed dialect direction | [`gemini-3.8-flash-tts`](https://docs.cloud.google.com/gemini/platform/models/gemini/3-8-flash-tts) | `global`, `us`, `eu` |

Nano Banana 3 reached general availability on December 8, 2026. Keep the
requested location even if that limits model choice.

## Send one request

Use [REST v1 generateContent](https://docs.cloud.google.com/gemini-enterprise-agent-platform/reference/rest/v1/projects.locations.publishers.models/generateContent)
with [Application Default Credentials](https://cloud.google.com/docs/authentication/provide-credentials-adc).

```text
POST https://{host}/v1/projects/{project}/locations/{location}/publishers/google/models/{model}:generateContent
```

Use `aiplatform.googleapis.com` for `global`, `aiplatform.us.rep.googleapis.com`
for `us` and `aiplatform.eu.rep.googleapis.com` for `eu`. Check for blocked
prompts, a `STOP` finish reason and one usable `inlineData` part. Ignore thought
parts. Verify the MIME type and decode the Base64 payload.

## Generate an image

Use the [image generation guide](https://docs.cloud.google.com/gemini/platform/models/capabilities/image-generation)
for `generationConfig.imageConfig`. The command sets `aspectRatio`, `imageSize`
and `imageOutputOptions.mimeType` for one local PNG or JPEG.

- On Nano Banana 3, `--background transparent` sends `TRANSPARENT` and requires
  a [four-channel PNG](https://docs.cloud.google.com/gemini/platform/models/capabilities/transparent-images).
  JPEG supports only opaque output.
- Prefer 1K or 2K for inline responses. The command accepts 4K, but large
  responses can time out. For large 4K or 8K work, Google recommends streaming
  or Cloud Storage. Those delivery paths and custom pixel dimensions are
  outside this command. See [image limits](https://docs.cloud.google.com/gemini/platform/models/capabilities/gemini-image-generation-limitations).

## Generate narration

Follow [Gemini TTS](https://docs.cloud.google.com/gemini/platform/models/text-to-speech)
and the [3.8 migration guide](https://docs.cloud.google.com/gemini/platform/models/text-to-speech/migration-guide).
Send the script as `parts[].text`, style as `parts[].speechMetadata.style`
and a built-in voice as `generationConfig.speechConfig.voiceConfig.voice`.
Set `responseModalities` to `["AUDIO"]` and request `AUDIO_WAV` in
`generationConfig.responseFormat[].audio` with `sampleRate` 24000 or 48000.
The unary response already contains a complete mono 16-bit WAV file.
Adding a second RIFF header corrupts it.
