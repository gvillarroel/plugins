# OpenAI media API reference

Reviewed against official documentation on **2026-12-12**.
For a request about the latest API, check the [changelog](https://developers.openai.com/api/docs/changelog)
and [deprecations](https://developers.openai.com/api/docs/deprecations) first.
Then verify the model on its endpoint page. If offline, give the review date
and explain that availability has not been rechecked.

## Select a model

| Task | Model ID | Official reference |
| --- | --- | --- |
| Fast image iteration | `gpt-image-2.6-flare` | [Flare](https://developers.openai.com/api/docs/models/gpt-image-2.6-flare) |
| Detailed scene or layout | `gpt-image-2.6-sunburst` | [Sunburst](https://developers.openai.com/api/docs/models/gpt-image-2.6-sunburst) |
| Reproduce an existing 2.5 workflow | `gpt-image-2.5-flare` (CLI default) or `gpt-image-2.5-sunburst` | [Image guide](https://developers.openai.com/api/docs/guides/image-generation) |
| Generate a voiceover from a script | `gpt-audio-1.5` | [GPT Audio](https://developers.openai.com/api/docs/models/gpt-audio-1.5) |

The November 4 release added GPT Image 2.6. For new image integrations use
[2.6 Flare or Sunburst](https://developers.openai.com/api/docs/guides/image-generation#gpt-image-26).
Select a model explicitly when reproducing an earlier generation.

## Generate a still image

Use [POST /v1/images/generations](https://developers.openai.com/api/reference/resources/images/methods/generate)
on `api.openai.com`. Send a JSON body with `model`, `prompt`, `size`, `quality`,
`background` and `output_format`. Decode `data[0].b64_json`.

- Use `--complexity low|medium|high` to control planning on 2.6. Omitting the
  field leaves the current service default of `high`. Omit it for 2.5.
- Set rendering quality independently with `--quality auto|low|medium|high|xhigh|max`.
  The CLI defaults to `medium`. Higher settings can consume more tokens.
- Use [supported dimensions](https://developers.openai.com/api/docs/guides/image-generation#size-and-quality-options)
  or `auto`. Each side must be a multiple of 16 and at most 3840 pixels.
  The image must contain 655,360 to 8,294,400 pixels with a ratio from 1:3 to 3:1.
- The command writes PNG, JPEG or WebP. Use PNG or WebP for transparency.
  The API also offers editing, SVG and animated GIF workflows outside this command.

## Generate narration

Use [POST /v1/chat/completions](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create)
with [audio output](https://developers.openai.com/api/docs/guides/audio-chat-completions).
Request `modalities: ["text", "audio"]`, set `audio.voice` and `audio.format`,
and keep the script separate from delivery instructions. Read
`choices[0].message.audio.data` after checking the finish reason and refusals.
The command supports MP3, WAV and FLAC. Verify spoken names, numbers and wording.

The [Speech API notice](https://developers.openai.com/api/docs/guides/text-to-speech)
schedules `tts-1`, `tts-1-hd` and `gpt-4o-mini-tts` for shutdown on January 6, 2027.
OpenAI directs those integrations to [GPT Realtime 2.1 mini](https://developers.openai.com/api/docs/models/gpt-realtime-2.1-mini)
through Realtime. That migration requires a different protocol. This command
uses Chat Completions for file generation and never calls `/v1/audio/speech`.
