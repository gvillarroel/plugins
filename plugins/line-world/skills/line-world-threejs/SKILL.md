---
name: line-world-threejs
description: Builds editable, deterministic Three.js shots and transparent video overlays for Line World. Use for spatial mechanisms, exploded views, conveyors, cinematic WebGL shots, despieces 3D, rótulos anclados and MP4 or alpha MOV in colorset1 or colorset2.
---

# Line World Three.js

Use depth when it explains a relationship. For a timeline, threshold or comparison use [Line World D3](../line-world-d3/SKILL.md). Use a sourced photograph for an identified product. The models here illustrate a mechanism and do not document a specific device.

![Processor layers and package transfer](assets/examples/reading-poses.jpg)

## Choose the motion

| Example | What to follow | Stable focus IDs in label order |
| --- | --- | --- |
| [processor](assets/examples/processor.json) | The heat sink lifts first. The processor separates from the board and the camera settles. | sink, chip, board |
| [conveyor](assets/examples/conveyor.json) | The parcel moves with the rollers, pauses below the scanner and reaches the exit beacon. | entry, reader, exit |

Leave the colorset unset or use `auto`. The [shared video roles](../line-world-video/assets/palettes/video-colors.json) start with `colorset1`. The chip and board use red and gray 900. The conveyor has three simultaneous identities, so it automatically uses `colorset2` for the red parcel, blue intake and green exit. Pinning that same palette keeps the materials identical across versions. Position, silhouettes and labels preserve identity even when colors repeat. Inspect `paletteDecision` and material colors in the receipt before evaluating the lit scene.

When pinning `colorset1`, start with red and alternate gray 900 and 100, 800 and
200, 700 and 300, 600 and 400, ending with 500. The conveyor's light guide
has a dark upper edge. Use geometry and labels to keep similar materials distinct.

## Preview and export

Run these from this skill's directory within the installed Line World plugin. Use Python 3.11+, Chromium with WebGL 2 and, for movies, FFmpeg and FFprobe. Set `LINE_WORLD_BROWSER` to an installed Chrome or Chromium executable if needed. The HTML embeds the licensed Three.js modules and Open Sans, and works without a server. Use local Python if Playwright and Pillow are already installed.

```sh
uv run --script scripts/three_shot.py --scene processor --project /work/proof --size 720
uv run --script scripts/three_shot.py --data /work/proof/scene.json --project /work/master --size 1080 --render mp4 mov
uv run --script scripts/three_shot.py --scene conveyor --portrait --project /work/vertical --render mp4
uv run --script scripts/three_shot.py --data /work/vertical/scene.json --square --fps 30 --duration 4 --labels "Entrada principal" "Lector de barras" "Salida de carga" --project /work/square --render mp4
```

1. Choose a fresh output directory outside the skills. Open `scene.html` and press Space to pause or replay. Inspect the entrance, scan or separation, and final hold. Check the vertical version independently.
2. Edit `scene.json`. Supply three labels in model order or map them by ID as shown below. Use `[]` or `--no-labels` to remove labels and leaders. Names wrap to at most two lines. Shorten the named label if it cannot fit. Set `duration` from 2 to 60 seconds. The first 4% establishes the model, movement ends at 70% and the final 30% holds for reading.
3. Choose `--size` 360 for a draft or 720, 1080 (default), 2160 for delivery. Use the short edge. New scenes default to `--landscape` (16:9) at 24 fps. Use `--portrait` for 9:16 or `--square` for 1:1. `--fps` accepts 24, 25, 30, 50 or 60. Rebuilding with `--data` retains the original settings except for explicit overrides. A fractional final frame rounds up. Check `clock.frames` and `clock.duration_s` for the actual playback length.
4. Use `scene.png` for the transparent reading pose, `scene.mp4` for a silent shot on white, or `scene.mov` for straight-alpha compositing with [compose_insert.py](../line-world-video/scripts/compose_insert.py). The model stays visible at the boundaries. Cut during the hold. Keep labels over quiet areas and review faces and subtitles on the actual footage.
5. Check `receipt.json` for native dimensions, normalized ports, material tokens, seek repeatability, hashes and movie verification. The MOV path compares decoded samples against the browser's RGBA. Inspect final playback for occlusion and narration timing.

## Use the requested labels

For a square warehouse sequence, map each supplied label to its physical anchor in the input file. The keys remain stable across reframing and translation. Keep the original spelling and check accents in the exported pose.

```json
{
  "scene": "conveyor", "duration": 4, "colorset": "auto",
  "width": 1080, "height": 1080, "fps": 30,
  "labels": {
    "entry": "Entrada principal",
    "reader": "Lector de barras",
    "exit": "Salida de carga"
  }
}
```

## Drive a custom composition

Load `scene.html?capture=1`, await `window.ready`, then call `window.renderAt(seconds)` for each parent time relative to the shot or `window.renderFrame(index)` for a zero-based movie frame. Either stops automatic playback. The returned `ports` have stable IDs, normalized top-left coordinates and optional label boxes in pixels with their rendered lines. The canvas contains only the transparent shot. Keep the recorded dimensions and use the returned coordinates to synchronize a second view.

To author a new mechanism, start from the [processor model](assets/templates/processor.js) or the [conveyor model](assets/templates/conveyor.js) and [shot template](assets/templates/shot.html) in a working copy. Keep model transforms a pure function of progress, including rotations, indicator visibility and camera pose. Fit the union of projected geometry over the full motion. Use projected label anchors, test both orientations, and replay the same time after a backward seek. Keep model code trusted and scene data declarative.
