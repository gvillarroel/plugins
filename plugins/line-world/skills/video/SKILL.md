---
name: video
description: "Compose and render mixed-media Line World sequences with charts, footage, audio, one-bit backgrounds and isolated intro artwork. Includes an animated monochrome sea for one pixel style, mar con pocos puntos or Obra Dinn requests. Handles placement, synchronized timing, deterministic capture and verification."
---

# Video

For requests in Spanish or English, [identify the inputs and the requested result](../line-world-video/references/rutas-de-solicitud.md). For cuts between local clips, diagrams, 3D models, animated seas and data charts, use [the film manifest and offline preview](../line-world-video/references/pelicula-local.md). Keep the same width, height and frame rate throughout. For overlays or interactions between simultaneous layers, follow the composition steps below.

For a Spanish technical explainer on requirements, component boundaries, acceptance criteria, retries, event delivery, latency or queue capacity, use [the architecture producer](../line-world-video/references/arquitectura-de-software.md). Select a question from `python ../line-world-video/scripts/line_world.py explain --list`. Adapt the script and the assumptions before encoding a real case. Keep a supplied clip or an explicit specialist format in its original workflow.

For “show me examples” or “usa el ejemplo «…»”, use the [offline gallery and editable projects](../line-world-video/references/pelicula-local.md#elegir-un-ejemplo-editable). Match the selected example by name. Replace illustrative records and labels with the user's actual material before export. When several aspect ratios are requested, recompose each from the same source manifest and check that the cuts and audio still align.

When explaining a concept in parts, [plan the hierarchy and focus changes](../line-world-video/references/desglose.md) before composing the scene. Keep one main idea in focus. Retain only the context needed to understand it.

For a sea in motion, start with [the sparse red loop](../line-world-video/assets/examples/films/mar.json) in colorset1 red `#9e1b32`. Use the [bundled one-bit ocean](../line-world-video/references/one-bit-sea.md) for custom layers.
For a single image or an intro, [place one layer](../line-world-video/references/documentary-images.md#one-bit-artwork).
Keep the requested treatment local. Preserve live titles, data and other footage.

For reusable lower thirds, callouts, step markers or data graphics over a local video, use [the transparent overlays and timeline composer](../line-world-video/references/insertar-graficos.md). Keep the original master and apply all non-overlapping placements in one encode.

Read [palette-policy.md](references/palette-policy.md) before authoring or composing visuals. Use one exact colorset per shot. Start D3 and Three.js in automatic mode unless explicitly pinned. Check their palette decisions at each cut and report preserved source media separately.
Read [solid-surfaces.md](references/solid-surfaces.md) for solid-first category fills, black/white text on the actual fill, and palette exhaustion before border variants.

Use the story, palette and timing from `line-world-video` when assembling a Line World sequence. Own the source contract, output format, scene composition, cross-asset interaction, master timeline, final renderer, audio mux, review loop, and delivery gate. Do not recreate diagrams, charts, illustrations, 3D scenes, or standalone SVG-only video rendering that an available specialist skill owns.

Set `$env:VIDEO_SKILL` to this skill directory before copying bundled commands.

Read [arrow-visibility.md](references/arrow-visibility.md) when producing, importing or reviewing directional arrows. Audit actual shafts/heads at delivery scale.

For connected explanatory scenes, default to the smallest readable arrangement
of the retained concepts. Read [diagram compaction](references/composition-selection-guide.md#diagram-compaction)
before placement: reduce unused bounds and connector detours while preserving
producer geometry, legible text, complete heads, endpoint identity and motion
clearance. Keep the declared video dimensions and safe areas. Optimize charts
for useful information and comparable scales rather than spatial squeezing.

When a specialist is unavailable and a simple label-box fallback is needed,
read [compact fallback assets](references/compact-fallback-assets.md) and use
the bundled measured scene scaffold for its supported spine/feedback/branch
topology, or the single-asset scaffold before defining other placements.
Keep the fallback at native size while comparing scene placement.

## Ownership boundary

- Route each source visual to one producer. The producer owns its internal semantics, geometry, styling, animation hooks, and validation report.
- Keep D3, ECharts, PlantUML, Mermaid, Three.js, image generation, animated-SVG/GIF conversion, standalone SVG-to-video rendering, and Slidev authoring inside their specialist skills.
- Keep video-level placement, crop, scale, z-order, camera, timing, transitions, shared state, connectors, audio, capture, and encoding here.
- Exchange files and contracts, never sibling-skill source imports. If a preferred skill is unavailable in an isolated workspace, preserve the same artifact contract and record a concrete fallback reason.

## Workflow

1. Freeze source facts, exact output paths, scene IDs, duration, audience, and requested deliverables. Read `references/source-package.md` and `references/storyboard-contract.md` for source-backed work.
2. Declare the output before laying out a scene: exact pixel width and height, derived aspect ratio, fps, duration, background, safe areas, and resize policy. Do not substitute a nearby social or broadcast preset.
3. Read `references/tool-routing.md`, select only the required producers, and request one validated artifact per visual role. Require stable asset IDs, output paths, hashes, intrinsic dimensions or `viewBox`, transparency/background behavior, semantic ports, controllable states, provenance, and a producer report.
4. Plan composition after producer contracts exist. Read `references/composition-selection-guide.md`, `references/content-budget-and-fidelity.md`, and `references/composition-brief-contract.md` when the scene is dense, diagram-like, or source-bound.
5. For the supported measured fallback spine, use the generated contract and `--meaning` descriptions; read actual asset paths from it. Keep machine-generated JSON intact or customize it through a JSON parser/serializer. For other mixed scenes, read `references/scene-interaction-contract.md`, start from the complete `assets/templates/scene-contract.json` example, and create `source/scene-contract.json`. Use one normalized stage, explicit element bounds, layer order, named ports, shared events, property tracks, and interactions. Keep producer internals isolated. Do not inspect validator source to infer the schema; write the complete contract, run the validator, and use only its report for corrections.
6. Validate the scene contract before renderer work:

   ```powershell
   uv run --script $env:VIDEO_SKILL/scripts/validate_scene_contract.py source/scene-contract.json --project-root . --require-files --json
   ```

7. Build the deterministic browser compositor for SVG, raster photographs, GIF, HTML and video assets:

   ```powershell
   uv run --script $env:VIDEO_SKILL/scripts/build_composite_scene.py source/scene-contract.json src/index.html --project-root . --json
   ```

   The compositor exposes `window.renderConceptFrame(videoId, seconds, options)` and returns active element, interaction, and state IDs. It embeds SVGs without redrawing them and decodes GIF frames against the master clock.

   The [portrait, shot and sequence example](assets/examples/foto-plano-secuencia/README.md) renders all five asset types in landscape and portrait. Its verifier checks source pictures against the decoded film and seeks the native player backwards before checking the same frame again.
   Completed/persisted routes include a full visible head. Use validated
   normalized waypoints for separate feedback/branch gutters and inspect full
   head and token clearance; source/target ports must sit on the intended node
   boundary. The runtime refuses insufficient endpoint space.
8. Use the bundled browser renderer for heterogeneous scenes and the bundled Slidev recorder only for a deck-first source. Route a standalone SVG/Manim-native sequence to `manim-svg-video`; if broader composition follows, consume its MP4 and manifest as producer outputs.
   For planning-only scenes, follow the native capture command in
   [browser rendering](references/browser-rendering.md#planning-only-scene-review)
   and inspect its reported screenshot paths without encoding an MP4.
9. Read `references/transition-decision-guide.md` and `references/transition-plan-contract.md` for multi-scene work. Plan attention handoff and persistent semantic state before choosing an effect.
10. Render exact timestamps, inspect full-resolution frames and transition midpoints, create a contact sheet, review muted playback, correct failed scenes, rerender, and validate the MP4 dimensions, fps, duration, motion, and audio. Keep screenshots and temporary authoring files in the task workspace; avoid Windows `/tmp` paths. Rebuilding an existing compositor output requires `--force`. Set state/beat assertions from the actual scene contract rather than imposing a multi-scene count on a single-scene mechanism.

## Cross-element interaction rules

- Connect elements through named ports and scene events. Never make a Mermaid artifact call PlantUML code or a GIF query D3 state.
- Use the video scene bus for `signal`, `highlight`, `reveal`, `handoff`, `camera-follow`, and `data-state` interactions.
- Keep a single master clock. Pause autonomous CSS, SVG, GIF, canvas, iframe, and video timing during deterministic capture unless an adapter maps it to `seconds`.
- Inline SVG when an interaction targets an internal selector. Use element-local normalized ports when internals are opaque.
- Treat GIF internals as opaque. Animate the GIF container, or decode it to master-clock-controlled frames; do not claim internal-node interaction.
- Define geometry and semantic state separately: a connector may travel from one port to another while source and target state tracks control emphasis, visibility, or data state.
- Resolve ID collisions when several SVGs share a document. Preserve each producer's original artifact and apply namespacing only in the composed renderer.

## Routing map

- [Line World D3](../line-world-d3/SKILL.md) for SVG data geometry, comparisons, time series, targets and linked views.
- ECharts: conventional chart grammar and chart-specific SVG animation.
- PlantUML: UML, architecture, deployment, cloud, and notation-led technical diagrams.
- Mermaid: flow, sequence, state, relationship, schedule, and other Mermaid-native diagrams.
- [Line World Three.js](../line-world-threejs/SKILL.md) for meaningful depth, exploded views, camera motion and WebGL overlays.
- Image generation: raster illustration, texture, cutout, or visual plate.
- Manim SVG video: standalone SVG-only sequencing and rendering; return an MP4 and composition manifest for optional downstream use here.
- Animated SVG to GIF: GIF conversion only; the video skill owns placement and synchronization afterward.
- Slidev/Anime.js or Slidev/ECharts: deck component authoring; the video skill owns recording and final media validation.

## Progressive disclosure

- `references/tool-routing.md`: producer selection, handoff fields, and ownership boundaries.
- `references/scene-interaction-contract.md`: mixed-media scene schema, ports, state bus, GIF behavior, and interaction patterns.
- `references/output-format-contract.md`: dimensions, ratios, safe areas, scaling, and variant rules.
- `references/source-package.md` and `references/storyboard-contract.md`: source freeze and shot planning.
- `references/composition-selection-guide.md`, `references/content-budget-and-fidelity.md`, and `references/composition-brief-contract.md`: spatial composition and fidelity accounting.
- `references/transition-decision-guide.md`, `references/transition-pattern-catalog.md`, and `references/transition-plan-contract.md`: multi-scene transitions.
- `references/browser-rendering.md`: deterministic browser capture, MP4 encoding, and review.
- `references/slidev-recording-workflow.md` and `references/slidev-recorder-options.md`: Slidev backend.

## Required delivery evidence

For a finished mixed-media video, provide the scene contract, specialist outputs and reports, built renderer, final MP4, render-state report, contact sheet, motion/quality reports, and the exact validation commands and results. A planning-only request may stop at validated source, composition, interaction, and transition contracts.

## Maintenance

After changing this skill, run its contract tests plus the repository validators. Use an isolated `pi` run before marking behavior done.

## Additional reference routes

Read only the resource matching the task.

- [Slidev Video Troubleshooting](references/slidev-recording-troubleshooting.md).
- [Slidev Video Quality](references/slidev-video-quality.md).
- [Source Preservation](references/source-preservation.md).
- [Source Preservation](references/transition-source-preservation.md).
