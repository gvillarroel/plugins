---
name: line-world-video
description: Creates explanatory videos with editable diagrams, animated infographics, narrated research, sourced photos, original-paper and website tours, D3, Three.js and Mermaid. Use for software architecture, requerimientos, componentes, criterios de aceptación, Line World, videos explicativos, diagramas animados, despieces 3D, infografías, rótulos e insertos transparentes. Includes one pixel style, Obra Dinn, fondos de mar animados con pocos puntos and single-ink intro layers. Offers an offline editor, reusable MOV/PNG overlays and incremental MP4 rendering. Visible titles are opt-in.
---

# Line World Video

Start with what the viewer needs to see, which source files are available, the target frame and duration, and any instructions limited to one element. For a mixed or ambiguous request, use [the request guide](references/rutas-de-solicitud.md) and `python scripts/line_world.py route "Empieza con apertura.mov y después muestra ventas.csv en D3"`. This suggests a workflow and missing inputs. Check it against the actual request, then run the selected producer. A routing response or a plan is never a rendered video.

For **software architecture, requirements and component behavior**, start with [the Spanish architecture workflow](references/arquitectura-de-software.md) and `python scripts/line_world.py explain --list`. Select the question first. Show a concrete failure, the rule or design that changes it, then a check the audience can reproduce. For a new subject, adapt the editable actors, actions, sources, assumptions and evidence before rendering. Use `explain --example requisitos --project /path/to/work --draft` for a starting point and `explain --project /path/to/work` to produce the verified narrated MP4. Use the eight unmodified stories only for demonstrations. The same guide covers a portable offline player, quizzes and continuous chaptered films.

For **one shot** run `from-brief solicitud.json --plan`. For **sequential shots**, use [the local film workflow](references/pelicula-local.md). It accepts a single table, individual JSON files or inline shots. Combine local footage, silent ocean loops, processor or conveyor models, diagrams and D3 in one frame size and clock. Start with a working example for a [vertical demonstration](assets/examples/films/cinta-vertical.json), [square technical explainer](assets/examples/films/monitor-cuadrado.json) or [single-ink film](assets/examples/films/tinta.json). Replace any illustrative data. For simultaneous layers, use the overlay composer or the mixed-media timeline.

**For a concept explained in parts**, first identify the viewer's question. Break the explanation into one main idea and the parts needed to answer it. Keep essential conditions and prerequisites. Rank the remaining details against that question. Use [progressive focus](references/desglose.md) and the [editable example](assets/examples/briefs/desglose.json) with `from-brief` or `film`. Shrink the parent toward the margin as a part enters, leave it there across siblings, and bring it back to center when it helps close the explanation. Keep scales and measured marks fixed in quantitative views.

**For an animated sea** ("one pixel style", "Obra Dinn", "Obra Gran Dim", "mar con pocos puntos"), use [the sparse red loop](assets/examples/films/mar.json) with `film` or add `{"ocean":{},"totalDuration":8}` as a shot. Keep colorset1 red `#9e1b32` over white, with no birds or lighthouse unless requested. Use the [ocean controls](references/one-bit-sea.md) for custom looping, placement and transparent MOV. For an isolated object, a still background or La Gioconda only in the opening, [place a single artwork layer](references/documentary-images.md#one-bit-artwork). Keep other objects, captions and data marks in their original style. An intro-only request ends at the opening cut.

**For a photograph or slide as a video shot**, set `{"still":{"source":"cover.png"},"totalDuration":4}`. Preserve its colors by default. Use `{"still":{"scene":"gioconda"},"totalDuration":3}` to confine the bundled AI interpretation to the opening. Review the crop and any size warnings in the plan. For a user-supplied image in one ink, set `"style":"one-bit"` inside that shot's `still` object.

**For measured changes**, use [Line World D3](../line-world-d3/SKILL.md) for common scales, gaps and optional targets. **For a mechanism in space**, use [Line World Three.js](../line-world-threejs/SKILL.md) for 3D shots or transparent MOV with projected labels. Both support a parent clock, portrait and landscape. Leave the colorset automatic unless the user pins one. Both producers start with `colorset1` and select `colorset2` when it improves separation. Check `paletteDecision` in the receipt.

**For a graphic over footage**, compare the [14 transparent inserts](assets/inserts/catalogo.png) and follow the [editing and export guide](references/insertar-graficos.md). Start with `python scripts/inserts.py gallery --output /path/to/work/galeria.html` to edit a template offline. Use `--match-video` to follow the source. For captioned Reels combine `--caption-safe --reel-safe` on compatible plates. Render only the chosen JSON to a transparent PNG or MOV. Reuse existing clips and compose the full timeline once. Check the actual frame for faces, subtitles and content hidden by the plate.

**For voice or captions**, use [the narration workflow](references/narrated-production.md). Keep the recording, cues and subtitle clock together. If asked to shorten a pause, use `narration_trim.py` on verified digital silence. For long subtitle lines start with `open_captions.py --paginate` and inspect the reading time of every page.

**For a diagram or infographic film**, pick the closest relationship from the [14 illustrated shots](assets/kit-gallery.jpg) or the [kit table](assets/kits/README.md). Use the ready-made local renderer first. Choose one question per shot, anchor the same entities across cuts, then show the mechanism, the evidence and the result. Keep only the shots that help answer the question.

When the user asks to browse moving examples, run `python scripts/video_gallery.py --list`, then build [the portable video gallery](references/pelicula-local.md#elegir-un-ejemplo-editable) with the relevant IDs. Its HTML includes the rendered videos and downloadable film manifests. For a single production request, render the requested scene directly.

If the request starts with a named gallery example, such as “Usa el ejemplo «Red de sensores»”, start a new editable project with `python scripts/line_world.py kit --example jerarquia --project /path/to/work`. For an existing project, use the example as a reference and preserve the edits. Adapt the rows, labels, shot durations and framing to the request before previewing. Retain the example data only when demonstrating the template.

Run from this directory. Replace `/path/to/work` with a project folder outside the plugin. For a process with before/after measurements, use `kit --sequence process`. For rates from disjoint groups, use `kit --sequence rates`. Replace the illustrative rows, focus and units in `film.json` with the actual records. Remove `titles` unless explicitly requested. For independent shots use `kit --kits flujo carga mejora` with your chosen IDs and edit each numbered JSON. Never present example records as evidence.

```sh
python scripts/line_world.py kit --sequence process --project /path/to/work
python scripts/line_world.py film --project /path/to/work --plan
python scripts/line_world.py film --project /path/to/work --preview
python scripts/line_world.py film --project /path/to/work
```

Check inputs before export. Open the silent preview for layout and pacing when helpful. Rerun `film` in the **same project** after edits. It reuses unchanged verified shots, checks the assembled movie and keeps earlier versions. Use the returned `movie` and `receipt`. Inspect the actual MP4, especially transitions, small labels, the final comparison and any voice cues. [Film workflow and costs](references/pelicula-local.md)

If asked for multiple frame shapes of the same edit, add `--formats 16:9 9:16 1:1` or specific sizes to each `film` command. Supply only the requested formats. Assign width and height to the overall manifest. The results in `formats` share the same cut times. Inspect each version independently, especially imported clips set to `cover`.

For a single standalone request, use `from-brief`. Preserve names, counts, shapes and times. Python runs the director and uv loads the renderer's dependencies. The renderer uses Chromium and FFmpeg. For bespoke layouts or parallel editorial review, consult the [model and cost guide](references/reparto-por-coste.md).

| What the viewer needs to check | Editable example | What to change |
| --- | --- | --- |
| The proportion across several groups and why averaging their percentages can give a different answer | [Combine counts](assets/examples/briefs/proporcion.json) | One row per disjoint group with the numerator and its denominator. Use the original counts. |
| Which piece moves and which stays in place | [Move an object](assets/examples/briefs/traslado.json) | One row per piece with its label, recognizable shape, starting place and ending place. Include pieces that stay. |
| How two series compare at the same time since each began | [Align two clocks](assets/examples/briefs/relojes.json) | Give each reading its series, start time, observed clock time and value. Use JSON `null` for a missing reading and `0` for an observed zero. |

```sh
python scripts/line_world.py from-brief solicitud.json --project plano
```

When `delivery` is `rendered`, open `movie` and retain its `receipt` and `output_sha256` with the editable inputs. Watch the opening, the change and the final hold at delivery size. Check the outcome against the original records, including missing readings, units and dates. For narration, listen across cuts and verify each caption and emphasis against the spoken phrase. Rerun revisions into a fresh output directory. For a handoff, follow `next_step` with the original records. [Guía breve en español](references/primer-plano.md)

Read the script and decide what the viewer should be able to verify in the last frame. Map each entity, datum and unit to the mark that proves the claim. For new data, geometric rearrangements and physical mechanisms, follow [the shot decision guide](../reference-motion/references/decidir-el-plano.md) and use the normal `from-brief` command.

For narrated diagrams, use the [pose and narration study](../reference-motion/references/poses-y-menciones.md). On the new recording, mark which object should already be visible, which label should become readable and which action or emphasis belongs to a spoken word. The `from-brief` command can bind these cues and include a local recording in the checked movie.

Start here for a Line World film. This skill owns the story, visual direction,
timing and final review. Use the companion skills for the particular diagrams,
sound, footage or delivery format the film needs.
When a film needs to explain data or a conceptual relationship, start with the viewer's question and the actual records. Use the [composition transfer guide](../reference-motion/references/transferir-composicion.md) even for an original film in a new domain. Preserve the requested visual form or treatment when one is specified. Choose an anchor the viewer can still recognize during the move, identify each moving entity from the source, and state which event changes its position, state or connection.

From this skill directory, run `python scripts/line_world.py from-brief solicitud.json --project plano` with the question, records and field mapping described in that guide. A supported diagram produces an editable `scene.json`, a verified `scene.mp4`, and `direction.json` with the layout and movement decisions. A rate, paired comparison or time series with a supported D3 binding produces its own editable `data.json`, offline `scene.html`, SVG, PNG and MP4. For other specialist handoffs, use the direction and the supplied records with the named producer to finish the shot. For an exact lookup, supply the source table. The director can export a still and a held movie for a compact table. Check `delivery` and the movie path before treating a specialist direction as a finished shot. Resolve an incomplete brief from the available context before assigning motion.
For a narrated comparison, give the subject, two measures and their source
to the [brief-to-video command](../line-world-motion-direction/references/brief-to-video.md).
It builds the graphic and its reading hold from the measured voice clock.
For a first hand-authored 15–20 second film, follow the [four-step example](references/first-film.md).

For a narrated explainer, give each spoken idea one visible focus. Coordinate
two related moves in dynamic beats and allow at most three independent elements
to move together, including a moving camera or footage surface. Keep numbers
and names still while they are being read. Use the [narrated film workflow](references/narrated-production.md)
to render from recorded speech, check each second and inspect the final MP4.
For a portable copy with captions visible on every player, use the
[open-caption export](references/narrated-production.md#open-caption-mp4). It reserves a separate band for up to two lines and keeps the whole image visible.
The composer inspects painted shapes at the source and accepts region checks
for the color of a chart, caption plate or background in the encoded movie.
For a critique of an existing export, use the [frame-linked note viewer](references/frame-notes.md)
to attach a decision to a precise element, phrase and range of frames.
For a chart with mixed signs, missing measurements or irregular dates, use
the [Line World D3 producer](../line-world-d3/SKILL.md). The [weekly markets
example](assets/examples/narrated-markets/README.md) includes dated closes, five
recorded voice tracks and both layouts. Run its producer with `--ejemplo --out`
and an output directory to render the horizontal film. Add `--formato vertical`
to render the phone layout. To carry one
subject through several shots, use [motion direction](../line-world-motion-direction/SKILL.md)
for a transfer, a traced series or a two-value comparison in the plugin palette.
For a generated
illustration, use the [Codex image workflow](references/codex-images.md).
For native editing, use the [Google Vids scene workflow](../line-world-google-vids/SKILL.md).
The plugin owns editable [sound direction](../line-world-sound/SKILL.md) and
[image direction](../line-world-images/SKILL.md) skills. Use them for a spoken
line, a picture-timed effect or an image that needs a deliberate shot and crop.

When a brief asks to reuse transitions or visual elements from an existing
video or channel, use the `reference-motion` skill. Bring its source-linked
components and timing evidence into this film's scene plan.
For a system explanation, identify the dependency, group, capacity or handoff. Choose a layout that preserves that relationship as the data change. Use the supplied endpoints to draw the links.
For graphic assets from that library, give its `generate_motion.py` script an editable JSON recipe. Use its checked output in the film and preserve the recipe with the project. Keep the reference video's measured timings as evidence. Set the production timing from the reading task and retain the destination after each handoff.
Use straight cuts for routine scene changes. Reserve an animated handoff for a change of section, comparison or move into detail that helps the viewer keep their bearings. Keep a highlighted value in place when introducing its peers. In review, distinguish the camera or scene change from movement inside a scene.

Turn the viewer's attention into a visible journey. Keep one continuous world,
one guiding dot, stable object identities, and one clock for all representations.
Keep the overall composition predominantly white, use grays for structure and
information, and reserve primary red for selective emphasis. Judge the visual
hierarchy of the complete composition; do not enforce pixel percentages or
derive a background split from this direction. Use colorset2 exceptionally when
multiple entities or independent data lines need additional distinct colors.
Keep those identities stable. Give primary red the leading accent role.
For colorset1 categories, start at red and alternate grays from the outside in
(900, 100, 800, 200, 700, 300, 600, 400, 500). Preserve ordered value ramps
and named semantic roles. Keep charcoal for text and fine details.
Avoid large black blocks. Read [color priority](references/color-priority.md)
when choosing fills or adapting imported producer palettes.
Use borderless solid gray for small objects and solid primary red for their
active emphasis, with readable internal text. Reserve white interiors and
discreet outlines for groups/containers. Preserve quantitative and brand colors;
never use pink object backgrounds. Mark item/group surface roles, then use the
shared theme's `finish` and reversible `focus` helpers for native SVGs.
Use white text and monochrome icons inside red objects. Read
[icon contrast and centering](references/icons-and-alignment.md) for background-aware
glyphs, two-axis content alignment and the one-command item audit.
Keep that guide in primary red `#9e1b32`. Vary its size with attention and travel;
let additional points encode actual quantities or categories. Read
[attention choreography](references/attention-choreography.md) when adapting
these behaviors, category colors or emission timing.
Default to no visible titles, subtitles, slogans or explanatory banners. Let the
figures occupy the frame in balance; retain only essential entity labels, values,
units and legends. Add a few contextual words only when the user explicitly asks
for a title, through `presentation.contextLabels` for the requested beat.
When dividing the presentation, partition the complete frame; place margins
inside sections and use each section for a related concept. Use spacing and
alignment to distinguish them. Do not draw a decorative center line, column
border or panel separator. Keep actual axes, table rules and semantic connectors.

## Plan the story

For website navigation or participation tutorials, read
[real website screenshot tours](references/website-tours.md). Select the native
light theme before capturing pages and interfaces; verify its visible result
and keep it consistent. Preserve the actual interface and account gates, then use the bundled
builder for source-pixel targets, measured audio cues and a downloadable MP4.

For a research-paper walkthrough, read [original-paper tours](references/paper-tours.md).
Use actual pinned PDF captures, source-region identities and measured narration
cues. Preserve the paper's figures, colors and values; apply the film theme to
added overlays and derived views. Use `paper_video.py` for cached page capture,
text-region lookup, deterministic preview, trajectory audit and scene rendering.
Default to one gradual camera entry followed by pans at a fixed scale. Keep
reading holds and skip unnecessary moves between nearby targets. Use clear
margin marks and the adjacent guide; protect source text and raster connectors
from emphasis ink. Never pulse in and out for each narrated item.

1. Preserve the requested facts, output paths, dimensions, language and duration.
   Mark synthetic data explicitly. Read [visual direction](references/visual-direction.md)
   for the sparse geometry, camera and palette rules.
2. Read [data storytelling](references/data-storytelling.md) for tabular inputs.
   Identify the question, meaningful values, units, comparison and caveats before
   choosing chart types. Bind focus by stable row ID, never by screen coordinates.
   Carry the selected relationship into the shot. For example, a shipment branching to three destinations needs one identified origin and three real endpoints. A comparison of the three delivery times needs a common scale and the measured durations. Set the arrival, order of change and reading hold from this film's narrative.
3. Read [timing](references/timing.md). Allocate arrival, reveal, travel and reading
   holds separately. Keep all scene boundaries and highlights derived from the
   project-owned `story.json`; never scatter absolute timestamps across code.
4. Before generating narration, read [subject-centered scripts](references/narration.md).
   Explain mechanisms, evidence and consequences; review production commentary
   with `narration_review.py`. Keep limitations that affect interpretation.
   For timing, read [speech-linked focus and label clearance](references/speech-focus.md).
   Bind each spoken reference to a semantic target and a measured audio time.
   Arrive beside the object, including separate destinations for repeated values.
   Audit text against other text, dividers, connectors and the guide's full size.
5. Before drawing physical objects, read [real objects and photographic treatments](references/documentary-images.md).
   Prefer verified photographs for documented hardware and other real objects.
   Use `documentary_assets.py` for cached originals, grayscale/edge/pixel/one-bit
   variants, credits and object-binding audits. Keep diagrams for explanatory
   mechanisms and relationships. Inspect recognition at actual delivery size.
   Keep secondary component photographs neutral; restore their reviewed original
   colors only during semantic focus, then return to gray. Use
   [photographic focus](references/photo-focus.md) for aligned pairs, editable
   transitions and the parent-clock pixel check.
6. When the story needs recognizable people or company marks, read
   [portraits and circular logos](references/people-and-logos.md). Research real
   source photographs and their contribution context, then use `media_assets.py`
   for cached acquisition, circular assets, attribution and graph-node exports.
   Keep photo/brand identity intact and reserve an adjacent attention port.
   Introduce every visible person by name and relevant contribution in both
   narration and a short adjacent caption. Bind their first spoken name to a
   distinct guide target. Run `people_context.py` before voice generation and
   again with actual source/audio observations before delivery; a face alone
   cannot explain who contributed or why they matter.

## Build and adapt

For static logos, photographs or concept groups, read
[gentle movement](references/gentle-motion.md). Use the bundled parent-clock
float and detail-camera presets, reserve the complete motion envelope, keep
the guide beside the displayed target, and use slow entry/hold/return timing.
Keep paper reading and quantitative geometry stable.

For each chart/diagram held in focus longer than two seconds, read
[long-focus motion](references/focus-motion.md). Animate a meaningful relation,
trace or restrained emphasis throughout the hold while preserving readable
labels and truthful data. The guide's movement alone does not satisfy this.
Use the bundled parent-clock runtime and actual-target pixel audit when helpful.

For revisions, read [incremental editing](references/incremental-editing.md)
before reading source or rewriting arrays. Use the semantic editor's bounded
inspection, stable-ID patches, shared CSS theme and dependency/continuity plan.
Let deterministic helpers perform repeated work; reserve model reasoning for
the narrative, representation choice and visual review.

For several simultaneous concepts, full-surface sections, or a broad comparison
of D3 and Mermaid, read [full-frame atlas](references/full-frame-atlas.md) and use
`init --layout atlas`. Its sixteen scenes include native Mermaid sources/SVGs,
linked D3 views and an exact coverage manifest. Choose useful complementary
representations; treat redundant pairings as comparisons, not default recipes.

Run the bundled builder to create an editable offline composition. Substitute
the actual loaded skill directory for `<skill-root>`; keep that directory read-only.

```text
uv run --script <skill-root>/scripts/line_world.py init --project film
uv run --script <skill-root>/scripts/line_world.py build --project film
```

`init` creates a small synthetic story and copies the runtime template, real D3,
GSAP, a local font, and licensed monochrome icons. `build` validates the story and
updates `story.js`, timing/selection manifests and the root composition duration.
It also creates a project-owned `theme.json`, compiled `theme.css` and editing
registry. Keep routine style changes in the theme rather than scattered SVG code.
Use `--story input.json` with `init` for supplied data. Edit generated project
files, not the skill. Preserve `window.renderAt(seconds)`, `window.snapshot()`
and the paused registered HyperFrames timeline when extending geometry.
Vendor files created by `init` live under `film/assets/vendor/`.
For a small custom narrated figure, copy only `assets/runtime/focus.js` into the
task workspace and author its HTML directly. Use `scripts/inspect_focus.py`
with `--html figure.html --times 2.2,4.1,5 --output focus-review.json
--screenshot preview.png` to perform local browser checks without scaffolding
the unrelated starter or probing dependency folders. The helper owns browser
discovery, font readiness, geometry checks and repeat seeking.

For changes to timing, palette, attention or data, use
`line_world.py update --project film --patch changes.json`. It validates a JSON
merge patch, saves the prior story, rebuilds dependent files and rolls back if
an asset fails. Unchanged edits skip rebuilding. Arrays replace whole arrays.

The starter supports 2–8 nonnegative paired rows and optional same-length
histories of at least two points. It is a worked visual grammar, not a reason to
force unrelated facts into before/after data. For other data, adapt the generated
scene and story contract using the reference's chart-selection guide.
For a localized linked starter, set the row labels, `unit`, and the story's
`copy.entity` and `copy.observations` values. The optional `copy` fields
`before`, `after`, `synthetic`, `observe`, `select`, `relate`, `compare`, and
`explain` default to English. A supplied SVG retains its own labels.

Read [producer handoff](references/producers.md) when using D3, Three.js, Mermaid or Iconify.
The plugin includes those companion skills; discover their actual installed
locations and prefer its dedicated `line-world-*` copies. Their defaults remove
document/gallery chrome and share this film's aesthetic and timing contract.
Exchange project-owned SVG/data/receipts,
not sibling imports. The standalone starter has a local D3 implementation and
small licensed SVG assets, so these companions are optional at runtime.
For plugin maintenance, read [dedicated profiles](references/plugin-profiles.md).

## Preview, test and deliver

For several existing videos, read [collection review](references/collection-review.md).
Use the batch reviewer to select one current delivery per production, route
source audits correctly, retain historical findings and reuse hash-bound checks.
Inspect actual encoded results before recording visual approval.

For prepared narrated clips or a visual-only revision, read
[reusable project delivery](references/project-delivery.md). Use
`project_delivery.py` to prepare measured assembly requests, cache local
assemblies and package portable inputs without project-specific code.
Run this standard-library/FFmpeg utility through uv; use `uv run --with pillow`
only when a separate custom image operation actually needs Pillow.

When the requested editor or voice provider is Google Vids, use the optional
`line-world-google-vids` companion to assemble the prepared clips and exact scripts
through its native interface. Measure generated voice durations before finalizing
the visual holds, preserve one guide/camera pose across scene joins, and verify
the downloaded native export. A local render remains available when that editor
is not requested or is unavailable; label its provenance accurately.

Read [rendering](references/rendering.md). The preview provides scrub, playback,
speed, beat selection, drag-to-pan and reset. Controls never appear in the film.
Run the deterministic browser audit before rendering:

```text
uv run --script <skill-root>/scripts/render_line_world.py --project film --audit-only --report audit.json
uv run --script <skill-root>/scripts/render_line_world.py --project film --output final.mp4 --report render.json
```

The bundled capture fallback renders exact timestamps with Playwright/FFmpeg.
Direct browser capture is the default; use `--capture svg` only when that
computed-SVG/resvg route is needed. This avoids the per-frame computed-style
export cost for ordinary video production.
For native HyperFrames, install the project's pinned dependency using project-local
caches, then use `node scripts/hf.ts lint`, `validate` and `render`. Keep the native
and fallback render evidence separate. Never call an unexecuted host installation
or native render verified.

Inspect the contact sheet and full-resolution hero/transition frames. Verify units,
table/chart agreement, focus transitions, arrow tips, label clearance, exact output
dimensions, frame count, duration and final state. Deliver the MP4, preview,
editable story, timing manifest, inspection images, and actual validation results.
For an adapted motion, inspect the decoded opening, the event in flight and the settled pose. Check that the same entity remains traceable, the connected endpoints follow their objects, and the final counts or values agree with the brief. Correct the movement or binding if the terminal pose reads correctly but the intermediate frame implies a different event.
Keep at least one explanatory object visible from the first encoded frame through
every pan and handoff. A guide dot, divider or empty panel is insufficient.
The default renderer checks source anchors and encoded content automatically.
For custom/native-editor films, run the whole-film review before delivery too.

For a complete visual revision, read [whole-film visual review](references/visual-review.md).
Use `scripts/review_video.py` to decode the actual movie, sample cue travel and
scene openings, scan guide geometry throughout the source clock, and produce
a cached gallery plus compact timestamped findings. Inspect and record the
visual decisions, correct the source, and repeat against the new native export.

For the reusable mechanisms and their contracts, read
[pattern recipes](references/pattern-recipes.md). Do not read acceptance galleries
or large vendor sources during ordinary use.

After changing a producer, run `python -B scripts/check_plugin.py --skill line-world-video --report qa.json` from this skill directory. Omit `--skill` to exercise the installed plugin's Python and Node regression scripts. `--list` prints the selected scripts. Each test runs in its own temporary directory. If its process exceeds five minutes, the runner stops that process tree and retries the script once in a fresh directory. Use `--test-timeout SECONDS` for a different limit. Python tests start in the current environment. When an import is missing, the runner can use uv to resolve the dependencies declared by the test. The receipt records completed scripts, skipped tests and diagnostics for failures.
