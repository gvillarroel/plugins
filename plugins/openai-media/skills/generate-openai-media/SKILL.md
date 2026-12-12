---
name: generate-openai-media
description: Generate a still image or turn a script into a spoken voiceover using the OpenAI API. Use for OpenAI, GPT Image or GPT Audio requests including transparent PNGs, Spanish narration, MP3, WAV and FLAC. Preview settings offline or save an actual file. For requests that name Vertex AI, use the Vertex AI plugin.
---

# Generate media with OpenAI

Use [generate.py](scripts/generate.py) with Python 3.11 or later. It uses only
the standard library. Resolve the script relative to this skill and keep the
working directory in the user's project. Each run creates one new file.

## Choose the output

For the newest image model, select `--model gpt-image-2.6-flare` for iteration
or `--model gpt-image-2.6-sunburst` for detailed scenes. The default stays on
2.5 for existing commands. For current models, limits or API changes, check the
[dated API reference](references/api.md) and recheck its official sources.

| Request | Defaults | Controls |
| --- | --- | --- |
| `image` from a description | `gpt-image-2.5-flare`, 1024×1024, medium quality | `--model`, `--size`, `--quality`, `--complexity` (2.6 only), `--background`. Save PNG, WebP or JPEG. Use PNG or WebP for transparency. |
| `speech` from a script | `gpt-audio-1.5`, voice `marin` | `--voice`, `--instructions`. Save MP3, WAV or FLAC. Keep delivery instructions separate from the spoken words. |

Use the requested language. For images include the subject, framing, lighting,
background and any text that must appear. For speech preserve the script and
specify accent, tone or pace only when relevant. This workflow covers new
images and spoken audio. It does not edit source images or compose music.

For 16:9 use `--size 1536x864` or `--size 2048x1152`. Both dimensions must be
multiples of 16. If delivery requires 1920×1080, render at 2048×1152 and resize
the result. Use `--quality low` for drafts.

## Generate

Run these examples from the skill directory or use an absolute script path.
Choose an existing destination directory. The extension sets the file format.

```sh
python scripts/generate.py image --model gpt-image-2.6-flare --prompt "A folded paper crane, soft side light, isolated" --complexity low --background transparent --output crane.png --dry-run
python scripts/generate.py speech --text "Hoy viajamos al sur de Chile." --voice marin --instructions "Warm Chilean Spanish, measured pace" --output tour.mp3 --dry-run
```

1. Use `--input script.txt` or `--input -` for UTF-8 files or stdin in place of
   `--prompt` or `--text`. Prefer these for private or multiline content.
   Use `image --help` or `speech --help` to list options.
2. Keep `--dry-run` for previews. It validates the request locally, needs no
   credentials and writes no media. For actual generation, use the
   `OPENAI_API_KEY` environment variable in the execution environment and
   omit `--dry-run`. Never put keys in prompts, commands or reports.
   The prompt or script and style instructions go to OpenAI for a billable request.
3. Read the JSON result. For a live run, verify the file and inspect the
   image or listen to the narration when possible. Check spelling and
   transparency or compare speech with the original script. A generative
   voice can depart from the text. Clearly disclose that the voice is AI-generated.
   Return the path and any checks still needed. A preview produces no file.

On a timeout check usage before repeating a request. Keep the selected
provider. A dry run cannot confirm model access or service availability.
